# Case Study: AI Sales Analysis Agent with Validated Anomaly Detection

## The problem

Small business owners collect sales data every day but rarely have time to analyze it. Important events hide in the numbers: a product quietly dying, a pricing error inflating revenue, a one day spike worth understanding. I wanted to build an agent that reads raw sales data and delivers a written weekly report a non technical owner can act on, and I wanted to prove the analysis was actually correct instead of just trusting the output.

## What I built

The project is a Python pipeline with three stages. First, a data generator creates a full year of realistic daily sales for a fictional coffee shop, six products with weekly rhythms, seasonal patterns, and a growth trend. Second, an analytics engine computes weekly statistics and detects anomalies using robust statistics such as median absolute deviation, which handles outliers better than a simple average. Third, a narrative layer sends the computed facts to the Claude API, which writes the weekly report in plain English. An email module and a GitHub Actions workflow deliver the report on a schedule every Monday.

The architecture follows a deliberate split: Python does all the math, and the AI only writes the story. This is cheaper, and more importantly it means the numbers in the report come from tested code instead of from a language model doing arithmetic.

## How I tested it

I seeded the generated data with four hidden anomalies of deliberately different shapes, documented in an answer key file: a five day shutdown with zero revenue, a single day viral spike about four times normal, a week where one product's revenue booked at ten times its real price while units stayed normal, and a slow product collapse starting in October with no recovery. The detection code never sees the answer key. If the system is good, it should surface all four on its own and nothing else.

## What the testing found

The first version caught three of the four. It found the shutdown, the spike, and the pricing glitch, and it even reasoned correctly that normal units with inflated revenue meant a data entry error rather than real sales. But it completely missed the slow product decline, and it raised a false alarm on a different product that naturally fades every winter.

I traced the miss to a windowing bug. The decline detector compared the last four weeks against the previous eight weeks. By December the collapsed product had already been low for two months, so the comparison window was measuring low against low and saw no change. Any decline that starts early enough gets absorbed into its own baseline and becomes invisible. The false positive had the opposite cause: the detector had no concept of seasonality, so a cold weather drink dropping in winter looked like a problem.

The fix compared each product against its own earlier baseline so long running declines stay visible, and accounted for seasonal patterns so expected fades are not flagged. I locked the behavior in with a pytest suite of eight tests, including one that specifically requires the slow decline to still be caught months after it starts, and one that requires the seasonal fade to never be flagged. All eight pass, and the detector now finds all four planted anomalies with zero false positives.

## The final output

For the pricing glitch week, the finished report leads with the right warning: revenue reads 194 percent above normal, but nearly all of it is a suspected pricing error, so the real week was ordinary. It quantifies the distortion at roughly 21,000 dollars, tells the owner exactly what to check in the point of sale system, and separately notes that the rest of the menu had a healthy week. It also recognized that two separate flags, the sustained revenue spike and the per unit pricing error, shared one root cause, and said fixing the price would clear both. Generating the report costs about two cents per run.

## What this project demonstrates

Building the pipeline was the fast part. The real work was validation: planting ground truth, measuring the system against it, diagnosing why it failed, and writing tests so the fix can never silently break. AI generated code looks finished long before it is correct, and the difference only shows up when you test it against answers you already know.

## What I would improve next

Merging duplicate flags that share a root cause inside the detection layer instead of relying on the narrative step, connecting the pipeline to a real data source such as a point of sale export, and running the live email delivery end to end.
