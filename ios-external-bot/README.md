# RS EXTERNAL IOS | License bot

Independent Telegram bot, ZentryAuth Seller API, PostgreSQL. Private chats only. No credentials in source. The main branch and existing services remain unchanged.

## Render
Use a separate service from this branch; one instance only.
Build: `pip install -r ios-external-bot/requirements.txt`
Start: `python ios-external-bot/bot.py`
Environment:
- TELEGRAM_BOT_TOKEN (rotate exposed token through BotFather)
- ZENTRY_SELLER_KEY and ZENTRY_SELLER_SECRET (rotate exposed credentials; use matching pair)
- ADMIN_IDS (comma-separated numeric Telegram user IDs, verified by owner)
- DATABASE_URL (dedicated PostgreSQL database, not certificate bot DB)
- LICENSE_PREFIX (optional, default RSIOS)

Use an always-on plan for continuous polling; free hosting is not a 24/7 guarantee. Health endpoint returns 200 only after successful polling. Do not run more than one instance with this token.

## Commands
/start /id /buy /history /admin. Admin commands: /allow ID regular|vip|dev, /block ID, /credit ID USD, /price ID DAYS USD (ID 0 means global), /members, /pending, /resolve ORDER KEY, /refund ORDER. Prices default to unavailable, not zero; owner generation has no local balance debit but may consume upstream credits. Confirm uncertain orders in ZentryAuth before manual refund or resolve. No auto-retry of license creation. Payment is manual credit, not payment gateway. A timed-out external request may create a key; reconciliation is mandatory. Activation/expiry dates are not inferred.

## Verification
Check database connection and Telegram identity; approve a test reseller, configure a price, test insufficient balance and duplicate confirmation; test one authorized real key only after owner accepts upstream cost. Test ambiguous response and reconciliation. Never paste secrets into commits or logs.
