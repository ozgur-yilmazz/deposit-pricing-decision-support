# Deposit Pricing Decision Support

[Türkçe](README.md) | **English**

A small decision support system that recommends which rate a bank should offer on maturing deposits. Among the options that meet a liquidity target, it looks for the highest net interest contribution, writes an explanation and submits the decision for approval.

**Customer and deposit data is synthetic.** Two things are real: the policy rate decisions of the Central Bank of the Republic of Türkiye (CBRT) and the deposit rates that banks publish on their own pages.

**[Live demo](https://ozgur-yilmazz.github.io/deposit-pricing-decision-support/?lang=en)**: no installation needed. The program runs in the visitor's browser; there is no server and no secret key.

![Screen](docs/screen-en.png)

## The problem

A high rate keeps the deposits but lowers the margin. A low rate raises the margin but the money leaves. The system answers this question: *If I want at least 70% of the maturing amount to be renewed, which rate should I offer on each product, and what does that cost me?*

## Architecture

```
CSV files ──> ingest.py ──> SQLite ──> model.py ──> pricing.py ──> main.py (API) ──> dashboard
           validate       views      renewal     best rate         │
           quarantine                forecast                      ├─ explain.py   write + check text
                                                                   └─ security.py  roles, approval, audit log
```

| Layer | Job | Design decision |
|---|---|---|
| Data pipeline | Validates and loads the CSV files | A bad row is not deleted; it goes to quarantine with the reason. Loading is one transaction and can be repeated. If a product's last week or competitor data is missing, no recommendation is made. In the CBRT file, a single row that fails validation stops the load, because a skipped decision would mean using an old rate. |
| SQL | Competitor average, rate gap, last week | The calculation lives in one place, the views in `sql/schema.sql`. |
| Model | Estimates the renewal rate from the rate gap | A logistic curve with two coefficients. It can be explained to a decision maker in words. |
| Pricing | Searches for the most profitable set of rates that meets the target | A Lagrange multiplier, then improvement steps on one and two products. The multiplier gives the approximate cost of extra liquidity. |
| Bank comparison | Reads the banks' published rates and calculates scenarios for how many customers could be attracted | Only public pages allowed by robots.txt are read. A bank that cannot be read never gets a made-up rate; the old row stays with its old date. These rates are not used in the renewal model. |
| AI | Puts the result into sentences | It cannot set a rate. Text that fails the check is not shown. |
| Security | Identity, roles, approval | The person who prepares a recommendation cannot approve it. Log entries are linked by a hash chain, and recommendations are compared with the log. |

## How is the AI output checked?

The engine writes the sentences that state the decision, the total effect and the risk. The AI keeps them word for word and adds a comment. `verify()` checks the following:

- Are the engine's sentences in the text word for word, with every product and the risk scenario?
- Does every number in the comment exist in the cited fact, with the same unit and sign?
- Is the number's own name right before it? A recommended rate cannot be written as the "competitor average".
- Does the comment suggest a new direction or contradict the engine? Words such as "raise", "lower", "should" and "not" are not allowed in the comment.

The rules are strict on purpose: a correct sentence may be rejected because it uses different words. Falling back to the template is better than showing a wrong sentence.

If there is an error, the model sees it and tries once more. If it fails again, a rule-based template is shown. The "Faulty example" option on the screen demonstrates this with a text that is wrong on purpose.

The screen, the explanation and this check work in Turkish and English. Each language has its own number format, sentences and forbidden words in `app/language.py`.

**Limit:** The check covers numbers, their names and known direction words. It cannot judge a comment without numbers, such as "competitors are aggressive". That is why a person makes the final decision.

## Running it

Python 3.11 or later is required. Command names are in Turkish.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m app.cli kur        # setup: generates the data and prints two demo keys
uvicorn app.main:app         # http://127.0.0.1:8000, API docs: /docs
python -m app.cli banka      # reads the banks' rate pages (optional)
python -m app.cli degerlendir   # backtests the engine on the last 13 weeks
python -m pytest -q
```

### How does the live demo work?

`python demo/build.py` turns the app into a static site. The same Python code runs in the visitor's browser with Pyodide, a Python that runs on WebAssembly. The screen's `/api` requests do not go to the network; they go straight to this copy. Visitors therefore cannot see or change each other's data. Package versions and hashes are pinned. Text generation with Claude is off in the demo. The roles are for demonstration only, because both keys are generated in the visitor's own browser. The site is published when the `demo` job in GitHub Actions is started by hand.

Generating text with Claude is optional: set `ANTHROPIC_API_KEY` before starting the server. Without it, the template is used. When Claude is selected, only product-level totals are sent to the API.

## Results

On the last 13 weeks, which the model never saw, the average error of the renewal forecast is 1.2 to 2.7 percentage points depending on the product. Always predicting the historical average gives an error of 7.0 to 21.9 points. The data is generated with the same formula as the model, so this shows that the method is built correctly, not how well it would do with real customers. The competitor rate of that week is assumed to be known.

In the tests, the pricing engine is compared with every rate combination of four products; it may be at most 1% behind the best result. The method is approximate and does not guarantee the best result for every dataset.

If the engine had used the same renewal target as the actual rates in those 13 weeks, annual net contribution would have been TL 7.9 million higher on average. The target is set with the forecast, while the difference is measured with the known behaviour of the synthetic data; by that behaviour, expected renewal is also 0.04 to 0.20 points higher. FTP is calculated each week from the CBRT policy rate in force that day. Past rates were generated at random, so this does not mean a gain over a real pricing team.

## How many customers could we attract?

There is no data on which customer left which bank. The screen therefore gives three scenarios instead of one number:

`attracted = pool / number of banks × min(30%, switching per point × our rate advantage)`

This is calculated for each bank and added up. Switching per point is 1%, 3% and 6% in the low, medium and high scenarios. The pool, the targeted amount maturing at competitors, is an assumption entered by the user. Nobody is assumed to come from a bank whose rate is equal or higher. The net effect is the effect of changing the rate: it includes the cost of giving existing customers the same rate and subtracts the contribution of money that would come at today's rate anyway.

**What if only new customers get the rate?** The screen answers two separate questions:

- Does the campaign pay for itself? The extra interest paid to existing customers who move to the campaign is subtracted from the contribution of the new money. The "highest rate" is where this profit ends.
- Is it more profitable than keeping today's rate? The contribution of new money that would come today anyway is also subtracted.

With the rates of 29 December 2026 and these switching assumptions, the campaign is not more profitable than today's rate for any product. This result does not depend on the size of the pool or the share that moves; it holds even if no existing money moves. In most cases the campaign loses less than raising the rate for everyone, but for small increases it can be the other way round. Whether customers stay after the campaign ends is not included.

## Assumptions

The policy rate comes from `external/tcmb_1_hafta_repo.csv`, the others from `app/config.py`. Annual net interest contribution is calculated like this (z: required reserve ratio):

`renewed amount × [(1 − z) × FTP + z × rate paid on required reserves − deposit rate]`

| Value | Status |
|---|---|
| Policy rate, latest value 36% (since 23 October 2026) | [CBRT, 1 Week Repo table](https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Main+Menu/Temel+Faaliyetler/Para+Politikasi/Merkez+Bankasi+Faiz+Oranlari/1+Hafta+Repo) (Turkish), taken on 28 December 2026 |
| Required reserves: 17% up to 3 months, 10% for longer terms | [Table in the press](https://www.milligazete.com.tr/zorunlu-karsilik-nedir-bankalar-neden-para-ayirir-mevduat-orani-kac-tcmb-bu-sistemi-nasil-yonetiyor) (Turkish) |
| 30% paid on required reserves, FTP term spreads | Assumption |
| Banks' published rates | The banks' own pages, with date and link in `external/banka_faizleri.csv` |
| Switching shares, 30% cap, existing money moving to the campaign (10%), amount per customer (TL 100 thousand and 1 million) | Assumption |
| Competitor rates in the model, volumes, customer sensitivity | Synthetic |

## Known limits

- The CBRT file is not a live connection. After a new decision, a row must be added and `python -m app.cli yukle` (load) must be run. A recommendation uses the rate in force in the last deposit week, so a new decision has an effect once the deposit data reaches that date. A decision that was never added, or was added in the right format with a wrong value, goes unnoticed.
- A published rate is not the rate a customer gets by negotiating. Some rates are only for people without a time deposit at that bank and only for the first term; the screen says so. QNB's table depends on the total portfolio at the bank, not on the deposit amount. If a page layout changes, that bank cannot be read.
- Net contribution is annualised. Withholding tax, insurance premium and operating costs are not included.
- We set the rate ourselves, so cause and effect can get mixed up in real data. In production, small controlled price tests are needed.
- Competitors' reactions to our price are not modelled.
- The hash chain catches changes in the middle of the log. To catch the deletion of the last entries or a full rewrite of the chain, the latest hash must be stored elsewhere.
- In the stress scenario, competitor rates, FTP and the rate paid on required reserves move by the same amount.

Built with AI assistance. The code was also reviewed with a second AI tool; every finding was reproduced in code before it was accepted, and the fixes are covered by tests. Example: when the target was exactly at the reachable limit, a rounding difference sent the price search into an endless loop.
