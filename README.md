# Sri Anandha Jewelers - South Indian wedding jewelry (Flask + DynamoDB + EC2)

## Project structure

```
south-indian-jewelry/
├── application.py        # Flask app: all routes and business logic
├── quiz_data.py          # Quiz questions, answers (server-side), pass mark, discount
├── seed_items.py         # Loads the jewelry catalogue into ItemsTable
├── requirements.txt
├── iam_policy.json       # Least-privilege policy for the EC2 role
├── .env.example
├── templates/
│   ├── base.html  home.html  register.html  login.html  user_dashboard.html
│   ├── virtual_exhibition.html  wishlist.html
│   ├── checkout.html     # the shopping cart
│   ├── order.html        # billing form + order confirmation
│   ├── quiz.html  error.html
└── static/
    ├── css/style.css  js/app.js
    └── images/           # put product photos here (see seed_items.py for filenames)
```

## DynamoDB tables (create these by hand in the AWS console, region ap-southeast-2)

All keys are type String. On ItemsTable, add a global secondary index named `category-index` with partition key `category` (String) and projection All.

| Table | Partition key | Sort key | Purpose |
|---|---|---|---|
| UserTable | `email` | - | username, hashed password, login_count |
| ItemsTable | `item_id` | - | The catalogue: name, category, metal, weight_g, price, image. GSI `category-index` on `category` |
| WishlistTable | `email` | `item_id` | Saved items (reference + added_date only) |
| CartTable | `email` | `item_id` | Cart lines (quantity) |
| CouponTable | `email` | `code` | Quiz coupons: discount_percent, used |
| OrdersTable | `email` | `order_id` | Placed orders with a price snapshot of every line |

Wishlist and cart rows store only the `item_id`. Names, prices and images are looked up in ItemsTable, so a price change in one place is reflected everywhere, and the server never trusts a price sent by the browser.

## Run it

1. Create the six tables in the AWS console as listed above, then load the catalogue (needs AWS credentials: `aws configure` locally, or the EC2 role on the instance):

   ```bash
   pip install -r requirements.txt
   export AWS_REGION=ap-southeast-2
   python seed_items.py
   ```

2. Run locally:

   ```bash
   export SECRET_KEY="$(python3 -c 'import secrets;print(secrets.token_hex(32))')"
   python application.py        # http://localhost:5000
   ```

## Deploy on EC2 (Amazon Linux 2023)

1. Create an IAM role for EC2 using `iam_policy.json` (already set to account 857145818544) and attach it to the instance.
2. Security group: SSH (22) from your IP only, HTTP (80) from anywhere.
3. On the instance:

   ```bash
   sudo dnf update -y && sudo dnf install -y git python3-pip
   git clone https://github.com/<you>/<repo>.git && cd <repo>
   python3 -m venv venv && source venv/bin/activate
   pip install -r requirements.txt
   export AWS_REGION=ap-southeast-2 SECRET_KEY="<long random string>"
   sudo -E ./venv/bin/gunicorn -w 2 -b 0.0.0.0:80 application:application
   ```

   For a quick demo you can instead run `sudo -E PORT=80 ./venv/bin/python application.py`.
4. Open `http://<ec2-public-ip>`.
5. Run `python seed_items.py` once on the instance (inside the venv) if you have not loaded the catalogue yet.
6. Check data in the console: DynamoDB, Explore items.

## Optional: email the coupon

Set `SES_SENDER` to an address verified in Amazon SES (new SES accounts are in sandbox, so the recipient must be verified too). The coupon always appears on the dashboard whether or not email is configured. SNS is not used: it sends to topic subscribers, not to an arbitrary user's address, so SES is the right service for this.

## What was fixed from the original tutorial code

- One app name (`application`, with an `app` alias). The tutorial created `application` but used `app` in the routes.
- Coupons are really stored in CouponTable and consumed on order. The tutorial only set a session flag.
- Quiz is scored on the server. Consistent numbers: 15 questions, pass at 12, 10% off.
- Cart is persisted in CartTable and prices are recalculated from ItemsTable on every request.
- Registration no longer overwrites an existing account (conditional write).
- CSRF protection on every POST, session reset on login, secret key from the environment.
- No `debug=True` by default; gunicorn instead of the Flask dev server; least-privilege IAM.
- Prices are stored as integers (DynamoDB rejects floats).
