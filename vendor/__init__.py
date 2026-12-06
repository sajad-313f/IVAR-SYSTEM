"""IVAR vendor console: a separate program (NOT part of the system you sell) that issues activation codes.

Run it on your own machine / Codespace:  python -m vendor      (then open the forwarded port 8800)
Its private signing key is created on first run, kept encrypted with your passphrase in vendor_data/ (never in git) and never sent anywhere.
"""
