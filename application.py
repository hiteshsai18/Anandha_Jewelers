"""Sri Anandha Jewelers - South Indian wedding jewelry store.

Flask + DynamoDB, designed to run on EC2 with an IAM role (no access keys in code).
"""
import os
import secrets
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from functools import wraps

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from quiz_data import DISCOUNT_PERCENT, PASS_MARK, QUESTIONS

# --------------------------------------------------------------------------
# App + AWS setup
# --------------------------------------------------------------------------
application = Flask(__name__)
app = application  # alias, so both `app` and `application` work

_secret = os.environ.get("SECRET_KEY")
if not _secret:
    print("WARNING: SECRET_KEY is not set. Using an insecure development key.")
application.secret_key = _secret or "dev-only-insecure-key"
application.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

REGION = os.environ.get("AWS_REGION", "ap-southeast-2")
dynamodb = boto3.resource("dynamodb", region_name=REGION)

user_table = dynamodb.Table("UserTable")
items_table = dynamodb.Table("ItemsTable")
wishlist_table = dynamodb.Table("WishlistTable")
cart_table = dynamodb.Table("CartTable")
coupon_table = dynamodb.Table("CouponTable")
orders_table = dynamodb.Table("OrdersTable")

CATEGORIES = {
    "kasu-mala": "Kasu Mala",
    "temple-jewelry": "Temple Jewelry",
    "jhumkas": "Jhumkas",
    "vanki": "Vanki",
}
MAX_QTY = 5


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def now_str():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def clean(value):
    """DynamoDB returns numbers as Decimal. Turn them into int/float for Python and Jinja."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


@application.template_filter("inr")
def inr(value):
    """Format whole rupees the Indian way: 1,60,000."""
    digits = str(int(value))
    if len(digits) <= 3:
        return "₹" + digits
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join(groups + [tail])


def get_items(item_ids):
    """Fetch catalogue rows for a list of item_ids -> {item_id: item}."""
    ids = list(dict.fromkeys(item_ids))
    found = {}
    for start in range(0, len(ids), 100):  # BatchGetItem accepts up to 100 keys
        request_items = {"ItemsTable": {"Keys": [{"item_id": i} for i in ids[start:start + 100]]}}
        while request_items:
            resp = dynamodb.batch_get_item(RequestItems=request_items)
            for row in resp["Responses"].get("ItemsTable", []):
                found[row["item_id"]] = clean(row)
            request_items = resp.get("UnprocessedKeys") or None
    return found


def get_item(item_id):
    row = items_table.get_item(Key={"item_id": item_id}).get("Item")
    return clean(row) if row else None


def wants_json():
    return request.path.startswith("/api/")


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if "email" not in session:
            if wants_json():
                return jsonify(success=False, message="Please log in first."), 401
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


def count_rows(table, email):
    resp = table.query(KeyConditionExpression=Key("email").eq(email), Select="COUNT")
    return resp["Count"]


def active_coupons(email):
    rows = coupon_table.query(KeyConditionExpression=Key("email").eq(email))["Items"]
    return [clean(r) for r in rows if not r.get("used")]


def cart_summary(email):
    """Build the cart from CartTable + ItemsTable. Prices always come from the catalogue."""
    rows = cart_table.query(KeyConditionExpression=Key("email").eq(email))["Items"]
    catalogue = get_items([r["item_id"] for r in rows])
    lines, subtotal = [], 0
    for row in rows:
        item = catalogue.get(row["item_id"])
        if not item:  # item was removed from the catalogue
            continue
        qty = int(row["quantity"])
        line_total = item["price"] * qty
        lines.append({**item, "quantity": qty, "line_total": line_total})
        subtotal += line_total

    coupon, discount = None, 0
    code = session.get("coupon_code")
    if code:
        found = coupon_table.get_item(Key={"email": email, "code": code}).get("Item")
        if found and not found.get("used") and lines:
            coupon = clean(found)
            discount = subtotal * coupon["discount_percent"] // 100
        else:
            session.pop("coupon_code", None)
    return {"lines": lines, "subtotal": subtotal, "discount": discount,
            "total": subtotal - discount, "coupon": coupon}

def _deliver(to_email, subject, body):
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    if not user or not password:
        return
    msg = EmailMessage()
    msg["From"] = f"Sri Anandha Jewelers <{user}>"
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(os.environ.get("SMTP_HOST", "smtp.gmail.com"),
                          int(os.environ.get("SMTP_PORT", 587)), timeout=15) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        print("Email error:", exc)


def send_email(to_email, subject, body):
    """Send in a background thread so checkout never waits on the mail server."""
    threading.Thread(target=_deliver, args=(to_email, subject, body), daemon=True).start()
def send_coupon_email(to_email, username, code):
    """Optional: email the coupon through SES when SES_SENDER is configured."""
    sender = os.environ.get("SES_SENDER")
    if not sender:
        return
    try:
        boto3.client("ses", region_name=REGION).send_email(
            Source=sender,
            Destination={"ToAddresses": [to_email]},
            Message={
                "Subject": {"Data": f"Your {DISCOUNT_PERCENT}% coupon from Sri Anandha Jewelers"},
                "Body": {"Text": {"Data": (
                    f"Hi {username},\n\nCongratulations on passing the jewelry quiz!\n"
                    f"Use coupon {code} at checkout for {DISCOUNT_PERCENT}% off.\n")}},
            },
        )
    except ClientError as exc:  # never block the quiz result on email problems
        print("SES error:", exc)
def send_order_email(order):
    lines = [f"- {i['name']} x {i['quantity']}: {inr(i['price'] * i['quantity'])}" for i in order["items"]]
    if order["discount"]:
        lines.append(f"Coupon {order['coupon_code']}: -{inr(order['discount'])}")
    body = (f"Hi {order['customer']},\n\nThank you for your order {order['order_id']}.\n\n"
            + "\n".join(lines)
            + f"\n\nTotal: {inr(order['total'])} (cash on delivery)\n"
              f"Delivery address: {order['address']}\n"
              f"Phone: {order['phone']}\n\nSri Anandha Jewelers\n")
    send_email(order["email"], f"Order {order['order_id']} confirmed", body)

# --------------------------------------------------------------------------
# CSRF protection (forms send _csrf, fetch() sends X-CSRF-Token)
# --------------------------------------------------------------------------
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


@application.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token") or ""
        expected = session.get("_csrf", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, "Invalid or missing CSRF token. Reload the page and try again.")


@application.context_processor
def inject_globals():
    return {"csrf_token": csrf_token, "categories": CATEGORIES,
            "logged_in": "email" in session, "username": session.get("username")}


# --------------------------------------------------------------------------
# Public pages + auth
# --------------------------------------------------------------------------
@application.route("/")
def home():
    return render_template("home.html")


@application.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if "@" not in email or not username or len(password) < 8:
            flash("Enter a valid email, a username, and a password of at least 8 characters.", "error")
            return render_template("register.html", email=email, username=username)
        try:
            user_table.put_item(
                Item={"email": email, "username": username,
                      "hashed_password": generate_password_hash(password),
                      "login_count": 0, "created_at": now_str()},
                ConditionExpression="attribute_not_exists(email)",  # never overwrite an existing user
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                flash("An account with this email already exists. Log in instead.", "error")
                return render_template("register.html", email=email, username=username)
            raise
        flash("Account created. Log in to continue.", "success")
        return redirect(url_for("login"))
    return render_template("register.html")


@application.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = user_table.get_item(Key={"email": email}).get("Item")
        if user and check_password_hash(user["hashed_password"], password):
            user_table.update_item(Key={"email": email},
                                   UpdateExpression="ADD login_count :one",
                                   ExpressionAttributeValues={":one": 1})
            session.clear()  # fresh session after login
            session["email"] = email
            session["username"] = user["username"]
            return redirect(url_for("user_dashboard"))
        flash("Email or password is incorrect.", "error")
        return render_template("login.html", email=email)
    return render_template("login.html")


@application.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# --------------------------------------------------------------------------
# Dashboard + exhibition
# --------------------------------------------------------------------------
@application.route("/user_dashboard")
@login_required
def user_dashboard():
    email = session["email"]
    return render_template("user_dashboard.html",
                           coupons=active_coupons(email),
                           wishlist_count=count_rows(wishlist_table, email),
                           cart_count=count_rows(cart_table, email),
                           pass_mark=PASS_MARK)


@application.route("/virtual_exhibition")
@login_required
def virtual_exhibition():
    return render_template("virtual_exhibition.html", category=None, items=[])


@application.route("/virtual_exhibition/<category>")
@login_required
def exhibition_category(category):
    if category not in CATEGORIES:
        abort(404)
    resp = items_table.query(IndexName="category-index",
                             KeyConditionExpression=Key("category").eq(category))
    items = sorted((clean(i) for i in resp["Items"]), key=lambda i: i["price"])
    email = session["email"]
    saved = {r["item_id"] for r in
             wishlist_table.query(KeyConditionExpression=Key("email").eq(email))["Items"]}
    return render_template("virtual_exhibition.html", category=category, items=items, saved=saved)


# --------------------------------------------------------------------------
# Wishlist
# --------------------------------------------------------------------------
@application.route("/wishlist")
@login_required
def wishlist():
    rows = wishlist_table.query(KeyConditionExpression=Key("email").eq(session["email"]))["Items"]
    catalogue = get_items([r["item_id"] for r in rows])
    entries = [{**catalogue[r["item_id"]], "added_date": r["added_date"]}
               for r in rows if r["item_id"] in catalogue]
    return render_template("wishlist.html", entries=entries)


@application.route("/api/wishlist/add", methods=["POST"])
@login_required
def api_wishlist_add():
    item_id = (request.get_json(silent=True) or {}).get("item_id")
    item = get_item(item_id) if item_id else None
    if not item:
        return jsonify(success=False, message="That item is not in the catalogue."), 404
    wishlist_table.put_item(Item={"email": session["email"], "item_id": item_id, "added_date": now_str()})
    return jsonify(success=True, message=f"{item['name']} added to your wishlist.")


@application.route("/api/wishlist/remove", methods=["POST"])
@login_required
def api_wishlist_remove():
    item_id = (request.get_json(silent=True) or {}).get("item_id")
    if not item_id:
        return jsonify(success=False, message="Item ID is missing."), 400
    wishlist_table.delete_item(Key={"email": session["email"], "item_id": item_id})
    return jsonify(success=True, message="Removed from your wishlist.")


@application.route("/api/wishlist/move_to_cart", methods=["POST"])
@login_required
def api_wishlist_move_to_cart():
    item_id = (request.get_json(silent=True) or {}).get("item_id")
    item = get_item(item_id) if item_id else None
    if not item:
        return jsonify(success=False, message="That item is not in the catalogue."), 404
    ok, message = add_to_cart(session["email"], item_id)
    if ok:
        wishlist_table.delete_item(Key={"email": session["email"], "item_id": item_id})
        message = f"{item['name']} moved to your cart."
    return jsonify(success=ok, message=message)


# --------------------------------------------------------------------------
# Cart
# --------------------------------------------------------------------------
def add_to_cart(email, item_id):
    try:
        cart_table.update_item(
            Key={"email": email, "item_id": item_id},
            UpdateExpression="ADD quantity :one SET added_date = if_not_exists(added_date, :now)",
            ConditionExpression="attribute_not_exists(quantity) OR quantity < :max",
            ExpressionAttributeValues={":one": 1, ":max": MAX_QTY, ":now": now_str()},
        )
        return True, "Added to your cart."
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False, f"You can order at most {MAX_QTY} of one piece."
        raise


@application.route("/checkout")
@login_required
def checkout():
    return render_template("checkout.html", cart=cart_summary(session["email"]))


@application.route("/api/cart/add", methods=["POST"])
@login_required
def api_cart_add():
    item_id = (request.get_json(silent=True) or {}).get("item_id")
    item = get_item(item_id) if item_id else None
    if not item:
        return jsonify(success=False, message="That item is not in the catalogue."), 404
    ok, message = add_to_cart(session["email"], item_id)
    if ok:
        message = f"{item['name']} added to your cart."
    return jsonify(success=ok, message=message)


@application.route("/api/cart/update", methods=["POST"])
@login_required
def api_cart_update():
    data = request.get_json(silent=True) or {}
    item_id = data.get("item_id")
    try:
        qty = int(data.get("quantity"))
    except (TypeError, ValueError):
        return jsonify(success=False, message="Quantity must be a number."), 400
    if not item_id:
        return jsonify(success=False, message="Item ID is missing."), 400
    key = {"email": session["email"], "item_id": item_id}
    if qty < 1:
        cart_table.delete_item(Key=key)
    else:
        try:
            cart_table.update_item(Key=key, UpdateExpression="SET quantity = :q",
                                   ConditionExpression="attribute_exists(item_id)",
                                   ExpressionAttributeValues={":q": min(qty, MAX_QTY)})
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return jsonify(success=False, message="That item is not in your cart."), 404
            raise
    return jsonify(success=True, message="Cart updated.")


@application.route("/api/cart/remove", methods=["POST"])
@login_required
def api_cart_remove():
    item_id = (request.get_json(silent=True) or {}).get("item_id")
    if not item_id:
        return jsonify(success=False, message="Item ID is missing."), 400
    cart_table.delete_item(Key={"email": session["email"], "item_id": item_id})
    return jsonify(success=True, message="Removed from your cart.")


@application.route("/coupon/apply", methods=["POST"])
@login_required
def coupon_apply():
    code = request.form.get("code", "").strip().upper()
    found = coupon_table.get_item(Key={"email": session["email"], "code": code}).get("Item") if code else None
    if not found or found.get("used"):
        flash("That coupon code is not valid for your account.", "error")
    else:
        session["coupon_code"] = code
        flash(f"Coupon {code} applied.", "success")
    return redirect(url_for("checkout"))


@application.route("/coupon/remove", methods=["POST"])
@login_required
def coupon_remove():
    session.pop("coupon_code", None)
    return redirect(url_for("checkout"))


# --------------------------------------------------------------------------
# Quiz
# --------------------------------------------------------------------------
@application.route("/quiz", methods=["GET", "POST"])
@login_required
def quiz():
    questions = [{"text": q, "options": opts} for q, opts, _ in QUESTIONS]
    if request.method == "POST":
        score, review = 0, []
        for n, (text, options, correct) in enumerate(QUESTIONS):
            picked = request.form.get(f"q{n}")
            picked = int(picked) if picked in ("0", "1", "2") else None
            is_right = picked == correct
            score += is_right
            review.append({"text": text, "right": is_right, "answer": options[correct]})
        passed = score >= PASS_MARK
        code = None
        if passed:
            email = session["email"]
            existing = active_coupons(email)
            if existing:
                code = existing[0]["code"]  # one unused coupon at a time
            else:
                code = f"WON{DISCOUNT_PERCENT}-{secrets.token_hex(3).upper()}"
                coupon_table.put_item(Item={"email": email, "code": code,
                                            "discount_percent": DISCOUNT_PERCENT,
                                            "used": False, "created_at": now_str()})
                send_coupon_email(email, session["username"], code)
        result = {"score": score, "total": len(QUESTIONS), "passed": passed,
                  "code": code, "review": review}
        return render_template("quiz.html", questions=questions, result=result,
                               pass_mark=PASS_MARK, discount=DISCOUNT_PERCENT)
    return render_template("quiz.html", questions=questions, result=None,
                           pass_mark=PASS_MARK, discount=DISCOUNT_PERCENT)


# --------------------------------------------------------------------------
# Order
# --------------------------------------------------------------------------
REQUIRED_FIELDS = ["first_name", "last_name", "street_address", "city", "state", "postal_code", "phone"]


@application.route("/order", methods=["GET", "POST"])
@login_required
def order():
    email = session["email"]
    cart = cart_summary(email)
    if not cart["lines"]:
        flash("Your cart is empty. Add a piece before checking out.", "error")
        return redirect(url_for("checkout"))

    form = {k: request.form.get(k, "").strip() for k in REQUIRED_FIELDS}
    if request.method == "POST":
        missing = [k for k, v in form.items() if not v]
        phone_digits = "".join(c for c in form["phone"] if c.isdigit())
        if missing or len(phone_digits) < 10:
            flash("Fill in every billing field, including a phone number of at least 10 digits.", "error")
            return render_template("order.html", cart=cart, form=form, order=None)

        if cart["coupon"]:  # mark used first; the condition stops double use
            try:
                coupon_table.update_item(
                    Key={"email": email, "code": cart["coupon"]["code"]},
                    UpdateExpression="SET used = :t, used_at = :now",
                    ConditionExpression="used = :f",
                    ExpressionAttributeValues={":t": True, ":f": False, ":now": now_str()})
            except ClientError as exc:
                if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                    session.pop("coupon_code", None)
                    flash("That coupon was already used. Review your total and try again.", "error")
                    return redirect(url_for("checkout"))
                raise

        order_id = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:6].upper()
        placed = {
            "email": email, "order_id": order_id, "placed_at": now_str(),
            "customer": f"{form['first_name']} {form['last_name']}",
            "phone": form["phone"],
            "address": f"{form['street_address']}, {form['city']}, {form['state']} {form['postal_code']}",
            "payment_method": "Cash on delivery",
            "items": [{"item_id": l["item_id"], "name": l["name"], "price": l["price"],
                       "quantity": l["quantity"]} for l in cart["lines"]],
            "subtotal": cart["subtotal"], "discount": cart["discount"], "total": cart["total"],
            "coupon_code": cart["coupon"]["code"] if cart["coupon"] else None,
        }
        orders_table.put_item(Item=placed)
        with cart_table.batch_writer() as batch:
            for line in cart["lines"]:
                batch.delete_item(Key={"email": email, "item_id": line["item_id"]})
        session.pop("coupon_code", None)
        return render_template("order.html", cart=cart, form=form, order=placed)

    return render_template("order.html", cart=cart, form=form, order=None)


@application.errorhandler(404)
def not_found(_):
    return render_template("error.html", code=404, message="We couldn't find that page."), 404


@application.errorhandler(400)
def bad_request(err):
    if wants_json():
        return jsonify(success=False, message=err.description), 400
    return render_template("error.html", code=400, message=err.description), 400


if __name__ == "__main__":
    application.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)),
                    debug=os.environ.get("FLASK_DEBUG") == "1")
