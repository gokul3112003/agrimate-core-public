# AGRIMATE: who might pay (hypotheses, untested)

Nothing here has been validated. No buyer has been spoken to, and no price has been tested. Each
hypothesis says how it would be tested cheaply and what result would kill it.

The farmer never pays for the plan. A paywall in front of a fertilizer dose would push farmers back
to guessing, which is the problem the product exists to fix.

## 1. Input retailers (first to test)

**Why them:** the farmer is at the counter with the card at the moment of purchase. A plan in bags
is already a shopping list, and the dealer's own stock and prices can fill it in.

**Hypothesis:** ₹299 a month per shop for a counter mode. It would add the shop's catalogue and
prices, print the plan in Tamil, and keep a log of plans made.

**Test:** 5 shops in one district for 2 weeks, on the existing app with a printed QR code. Measure
plans per shop per day, and how many plans become a sale of the planned quantities.

**Kill signal:** dealers won't use it at the counter, or they edit plans upward. That would mean
the incentive to oversell beats the plan, and the tool would only lend it credibility.

## 2. Farmer producer organisations (FPOs)

**Why them:** an FPO buys inputs in bulk before the season and wants members to apply the right
amounts.

**Hypothesis:** ₹10–20 per member per season for batch plans from members' cards, plus a summary
of the total urea, DAP and potash to order.

**Test:** one FPO for one season, with their member cards (which also gives the 50+ labelled real
cards the reader eval needs).

**Kill signal:** the FPO already orders by a blanket per-acre rule and sees no reason to change.

## 3. Extension programmes (KVKs, state agriculture departments)

**Why them:** their mandate is exactly this advice, and the Soil Health Card scheme is theirs.

**Hypothesis:** the software is given away. Paid setup and training per district, plus adding
profiles for new crops and regions from the published STCR equations.

**Kill signal:** the scheme starts printing bag counts for the farmer's own field size on the card.

## Cost side

- Reading a card costs CPU time only: no API bill and no GPU.
- SMS sign-in costs money per message (MSG91, after DLT registration). Shop and FPO modes could sign
  in the operator once instead of every farmer.
- Hosting: the database, API and web app fit free tiers. The ML service peaked at about 810 MiB, so it
  needs a paid instance of at least 1 GB or one small VM (see DEPLOYMENT.md).

## What would change the plan

- Real-card accuracy (the next milestone) comes out poor. Then typed entry becomes the main path
  and the pitch moves from reading the card to the bag plan with refusal.
- Farmers don't carry their cards. Then the FPO channel, which already holds member cards, matters
  more than retail.
