"""CartNow: a small demo shop. It exists so ThreadLine has a real product to watch.

Run locally (from this folder, with the venv active):
    python3 -m flask --app app run --port 5001 --debug
Then open http://127.0.0.1:5001
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

from flask import Flask, abort, redirect, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException
app = Flask(__name__)
app.logger.setLevel("INFO")
# The cart lives in a signed browser cookie; this key signs it. Set SECRET_KEY on Render.
app.secret_key = os.getenv("SECRET_KEY", "dev-only-not-secret")

# Prices are stored in cents (integers) so money never has rounding errors.
PRODUCTS = {
    "mug":      {"name": "Midnight Mug",       "price": 1500, "emoji": "☕", "tone": "#f6e7d8",
                 "blurb": "Ceramic, 350 ml. Keeps coffee hot through a long deploy."},
    "hoodie":   {"name": "On-call Hoodie",     "price": 4500, "emoji": "🧥", "tone": "#dfe7f5",
                 "blurb": "Heavy cotton fleece with a front pocket for your pager."},
    "sticker":  {"name": "Sticker Pack",       "price": 300,  "emoji": "✨", "tone": "#f3e3f1",
                 "blurb": "Five matte vinyl stickers for laptops and bottles."},
    "notebook": {"name": "Grid Notebook",      "price": 1200, "emoji": "📓", "tone": "#e3f1e6",
                 "blurb": "A5, 120 pages of dot grid paper. Lies flat."},
    "bottle":   {"name": "Steel Bottle",       "price": 2800, "emoji": "🧴", "tone": "#e2f0f3",
                 "blurb": "Double walled, 750 ml. Cold for 24 hours."},
    "cap":      {"name": "Everyday Cap",       "price": 2200, "emoji": "🧢", "tone": "#f4eddc",
                 "blurb": "Washed cotton twill with an adjustable strap."},
}

# Discount code -> percent off.
DISCOUNTS = {"WELCOME10": 10}

ORDERS: dict[str, dict] = {}       # in memory: fine for a demo shop
SUPPORT_MESSAGES: list[dict] = []  # every help request; each also becomes a Jira ticket when Jira is set up

# What a customer can pick on the Help form. Only "checkout" is a service ThreadLine knows,
# so only that topic gets a service label on the Jira ticket.
SUPPORT_TOPICS = {"checkout": "Paying or checkout", "order": "An order I placed", "other": "Something else"}
TOPIC_SERVICE = {"checkout": "checkout"}


def money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


app.jinja_env.filters["money"] = money


def order_total(items: dict[str, int], code: str | None) -> dict:
    """The business rule the demo will break: subtotal minus the discount.
    items maps product id -> quantity. Returns every figure the pages show."""
    subtotal = sum(PRODUCTS[pid]["price"] * qty for pid, qty in items.items())
    percent = DISCOUNTS.get((code or "").strip().upper(), 0)
    discount = subtotal * percent // 100
    return {"subtotal": subtotal, "percent": percent, "discount": discount, "total": subtotal - discount}

def get_cart() -> dict[str, int]:
    return {pid: qty for pid, qty in session.get("cart", {}).items() if pid in PRODUCTS and qty > 0}


def cart_lines(cart: dict[str, int]) -> list[dict]:
    return [{"id": pid, **PRODUCTS[pid], "qty": qty, "line": PRODUCTS[pid]["price"] * qty}
            for pid, qty in cart.items()]


@app.context_processor
def cart_badge():
    return {"cart_count": sum(get_cart().values())}


@app.get("/")
def shop():
    return render_template("shop.html", products=PRODUCTS)


@app.post("/cart/add")
def cart_add():
    pid = request.form["product"]
    if pid not in PRODUCTS:
        abort(404)
    cart = get_cart()
    cart[pid] = cart.get(pid, 0) + max(1, int(request.form.get("quantity", 1)))
    session["cart"] = cart
    return redirect(request.form.get("next") or url_for("cart"))


@app.post("/cart/update")
def cart_update():
    cart = get_cart()
    pid = request.form["product"]
    qty = int(request.form.get("quantity", 0))
    if qty > 0:
        cart[pid] = qty
    else:
        cart.pop(pid, None)
    session["cart"] = cart
    return redirect(url_for("cart"))


@app.get("/cart")
def cart():
    items = get_cart()
    return render_template("cart.html", lines=cart_lines(items), totals=order_total(items, None))


@app.route("/checkout", methods=["GET", "POST"])
def checkout():
    items = get_cart()
    if not items:
        return redirect(url_for("cart"))
    code = request.form.get("code", "")
    totals = order_total(items, code)
    if request.method == "POST" and request.form.get("action") == "place":
        order_id = f"CN-{secrets.token_hex(3).upper()}"
        ORDERS[order_id] = {"id": order_id, "lines": cart_lines(items), "totals": totals,
                            "name": request.form.get("name", ""), "email": request.form.get("email", ""),
                            "placed_at": datetime.now().strftime("%b %d, %Y %H:%M")}
        session["cart"] = {}
        return redirect(url_for("order", order_id=order_id))
    return render_template("checkout.html", lines=cart_lines(items), totals=totals,
                           code=code, form=request.form)


@app.get("/order/<order_id>")
def order(order_id):
    if order_id not in ORDERS:
        abort(404)
    return render_template("order.html", order=ORDERS[order_id])


def setting(name: str) -> str:
    """A server setting with spaces and line breaks removed: a value pasted with a trailing space
    or newline would otherwise make Jira reject the token without a clear reason."""
    return os.getenv(name, "").strip()


def jira_description(lines: list[str]) -> dict:
    """Jira Cloud's REST API v3 wants rich text as a document tree (Atlassian Document Format)."""
    return {"type": "doc", "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": line}]} for line in lines if line]}


def create_jira_ticket(sent: dict) -> str | None:
    """Open a ticket in Jira for one help request and return its key (e.g. KAN-7), or None.

    Needs JIRA_BASE_URL, JIRA_EMAIL and JIRA_API_TOKEN (an Atlassian API token) on the server.
    The customer's email stays in CartNow: the ticket carries the CartNow reference instead,
    so the address never reaches Jira, ThreadLine or Gemini.
    """
    base = setting("JIRA_BASE_URL").rstrip("/")
    email, token = setting("JIRA_EMAIL"), setting("JIRA_API_TOKEN")
    if not (base and email and token):
        app.logger.info("Jira is not set up (JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN); keeping %s in CartNow", sent["ticket"])
        return None
    labels = ["cartnow-support"] + ([TOPIC_SERVICE[sent["topic"]]] if sent["topic"] in TOPIC_SERVICE else [])
    fields = {"project": {"key": setting("JIRA_PROJECT_KEY") or "KAN"},
              "issuetype": {"name": setting("JIRA_ISSUE_TYPE") or "Task"},
              "summary": f"{SUPPORT_TOPICS[sent['topic']]}: {sent['message'].splitlines()[0][:100]}",
              "description": jira_description([
                  f"Customer message: {sent['message']}",
                  f"Order: {sent['order_id']}" if sent["order_id"] else "",
                  f"Error reference shown to the customer: {sent['reference']}" if sent["reference"] else "",
                  f"Sent from the CartNow Help page as {sent['ticket']}. Contact details are kept in CartNow."]),
              "labels": labels}
    auth = base64.b64encode(f"{email}:{token}".encode()).decode()
    for attempt in (fields, {k: v for k, v in fields.items() if k != "labels"}):
        req = urllib.request.Request(f"{base}/rest/api/3/issue", data=json.dumps({"fields": attempt}).encode(),
                                     headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json",
                                              "Accept": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as reply:
                return json.load(reply)["key"]
        except urllib.error.HTTPError as refused:
            detail = refused.read().decode(errors="replace")[:300]
            app.logger.warning("Jira refused ticket %s (%s): %s", sent["ticket"], refused.code, detail)
            if refused.code == 400 and "labels" in detail and "labels" in attempt:
                continue      # some project screens have no Labels field: try once more without it
            return None
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as failure:
            app.logger.warning("Could not reach Jira for %s: %s", sent["ticket"], failure)
            return None
    return None


def post_support_to_slack(text: str) -> None:
    """Tell #incidents through the CartNow Support app's incoming webhook. Runs in the background."""
    url = setting("SUPPORT_SLACK_WEBHOOK_URL")
    if not url:
        return
    req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=10).close()
    except (urllib.error.URLError, TimeoutError) as failure:
        app.logger.warning("Could not post the help request to Slack: %s", failure)


def support_reference() -> str:
    """A reference no other help request has, even after a restart: SUP-<month><day>-<4 random hex>.
    (A running count started again at SUP-001 whenever Render restarted the shop.)"""
    used = {m["ticket"] for m in SUPPORT_MESSAGES}
    while True:
        ref = f"SUP-{datetime.now():%m%d}-{secrets.token_hex(2).upper()}"
        if ref not in used:
            return ref


@app.route("/support", methods=["GET", "POST"])
def support():
    sent = None
    if request.method == "POST":
        topic = request.form.get("topic", "other")
        sent = {"ticket": support_reference(), "name": request.form.get("name", "").strip(),
                "email": request.form.get("email", "").strip(), "order_id": request.form.get("order_id", "").strip(),
                "topic": topic if topic in SUPPORT_TOPICS else "other",
                "reference": request.form.get("reference", "").strip()[:40],
                "message": request.form.get("message", "").strip()[:1000]}
        sent["jira"] = create_jira_ticket(sent)
        SUPPORT_MESSAGES.append(sent)
        shown = sent["jira"] or sent["ticket"]
        excerpt = sent["message"].replace("\n", " ")[:300]
        slack = f"New support ticket {shown} ({SUPPORT_TOPICS[sent['topic']]}) from a CartNow customer: {excerpt.rstrip('.')}."
        if sent["order_id"]:
            slack += f" Order {sent['order_id']}."
        threading.Thread(target=post_support_to_slack, args=(slack,), daemon=True).start()
    return render_template("support.html", sent=sent, topics=SUPPORT_TOPICS)


@app.get("/health")
def health():
    return {"status": "ok", "app": "cartnow"}
THREADLINE_URL = os.getenv("THREADLINE_URL")   # e.g. http://127.0.0.1:8000 ; unset = don't report

def send_to_threadline(signal):
    """Runs in the background, so the customer never waits. Retries while ThreadLine wakes up."""
    body = json.dumps(signal).encode()
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(f"{THREADLINE_URL}/signals", data=body,
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=60)
            app.logger.info("ThreadLine received %s (attempt %d)", signal["signal_id"], attempt)
            return
        except Exception as send_error:
            app.logger.warning("Attempt %d to report %s failed: %s", attempt, signal["signal_id"], send_error)
            time.sleep(5)


@app.errorhandler(Exception)
def report_crash(exc):
    if isinstance(exc, HTTPException):        # 404 etc. are normal answers, not crashes
        return exc
    now = datetime.now().astimezone()
    signal = {
        "signal_id": f"SIG-CN-{now:%H%M%S}-{secrets.token_hex(2).upper()}",
        "source": "cartnow",
        "service": "checkout" if request.path.startswith(("/checkout", "/cart")) else "storefront",
        "timestamp": now.isoformat(timespec="seconds"),
        "content": f"500 on {request.path}: {type(exc).__name__}: {exc}",
    }
    if THREADLINE_URL:
        thread = threading.Thread(target=send_to_threadline, args=(signal,), daemon=True)
        thread.start()
    else:
        app.logger.info("ThreadLine URL not set, skipping crash report")
    app.logger.error("Checkout crash reported as %s", signal["signal_id"])
    return render_template("error.html", signal_id=signal["signal_id"]), 500
