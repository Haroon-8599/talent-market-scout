# Talent Market Scout Brief: Data Analyst

## 1. Executive Summary

The Bangalore market for Data Analysts demonstrates active hiring with 40 retrieved postings from 35 distinct employers, maintaining a competitive hiring outlook. Job postings reflect demand signals only; candidate supply and actual time-to-hire cannot be measured from postings alone.

## 2. Key Insights

### Insight 1 [Medium Confidence]
- **Finding:** The analysis evaluated 40 relevant job postings from a provider-reported total of 199 listings across 35 unique employers in Bangalore.
- **Supporting Evidence:** 40 supporting posting(s) out of 40 relevant postings
- **Example Posting IDs:** `5964494066, 5964774530`
- **Caveat:** Retrieved postings represent a sample and do not reflect the total market.

### Insight 2 [Low Confidence]
- **Finding:** SQL is the most frequently cited technical skill, appearing in multiple analyzed data analyst postings.
- **Supporting Evidence:** 4 supporting posting(s) out of 40 relevant postings
- **Example Posting IDs:** `5983734064, 5993596793, 5996767200`
- **Caveat:** Skill frequencies are drawn from a limited sample size.

### Insight 3 [Low Confidence]
- **Finding:** Disclosed annual salaries show a median of 1,450,000 INR with a middle 50 range spanning from 1,100,000 INR to 1,600,000 INR based on 5 valid disclosed samples.
- **Supporting Evidence:** 5 supporting posting(s) out of 40 relevant postings
- **Example Posting IDs:** `5987233012, 5997996462, 5964494066`
- **Caveat:** Limited salary disclosure rate of 12.5% restricts broad compensation conclusions.

## 3. Recommendations

- **Suggested Job Title:** Data Analyst
- **Salary Band:** INR 1,100,000 - 1,600,000 annual (median INR 1,450,000, n=5 disclosed postings; 5-sample minimum met)
- **Top Skills to Lead With:** SQL, Data Analytics, Power BI, Python, Artificial Intelligence, Business Intelligence

## 4. Hiring Outlook

- **Category:** Competitive
- **Reason:** The demand-side hiring outlook is classified as Competitive based on moderate-to-active employer breadth.
- **Uncertainty:** Demand-side heuristic based solely on active job postings; candidate supply, interview funnels, and actual time-to-hire are unmeasured.

## 5. Run Notes

- **Original Request:** Data Analyst, Bangalore.
- **Search Retries:** 0
- **Search Termination Reason:** target_reached
- **Postings Analysed:** 40
- **Disclosed Salary Sample Count:** 5
- **Assumptions:**
  - Inferred compensation currency INR from market 'in'.
  - Market scope is strictly Bangalore, India (country code: in).
  - Currency is set to INR based on the location market.
  - Seniority is open across all levels as no specific experience tier was requested.
  - Work mode is open across remote, hybrid, and onsite options.
  - Applied configurable engineering defaults: target_posting_count=40, minimum_relevant_posting_threshold=15, date_range_days=30, max_search_retries=2.
  - All valid salaries are normalized to an annual period in the target currency.
  - Conversion factors applied strictly from known provider period metadata: annual=1x, monthly=12x (12 months/year), weekly=52x (52 weeks/year), hourly=2080x (40 hours/week * 52 weeks/year).
  - When both salary_min and salary_max exist, the representative value is the midpoint (min + max) / 2; single-bound postings use the reported bound. Percentiles use NumPy linear interpolation.
  - Provider-predicted salaries (salary_is_predicted=1), unknown-provenance salaries, invalid bounds, and missing salaries are excluded from primary disclosed-salary statistics.
  - Salary disclosure rate measures explicitly employer-disclosed salaries across relevant postings independently of currency conversion eligibility.
  - High confidence: >=50 supporting postings with strong coverage (>=80% batch success; >=30% salary disclosure & >=20 valid disclosed salaries for compensation).
  - Medium confidence: 20-49 supporting postings or >=50 postings with partial coverage/salary-disclosure limits.
  - Low confidence: <20 supporting postings or severe coverage gaps (disclosure <15%, valid salary n<20, batch success <50%).
  - Overall confidence never reads High when compensation confidence is Low; inspect dimension badges separately.
  - Confidence ratings indicate application evidence quality, not statistical probabilities.
- **Data Limitations:**
  - Five disclosed samples represent the minimum application threshold to report percentiles, not statistical market representativeness.

## 6. Evidence Registry

| Posting ID | Title | Employer | Date | Source URL |
| --- | --- | --- | --- | --- |
| `5969568911` | Data Analyst | Eurofins GSC IT DC | 2026-11-18T06:48:50Z | https://www.adzuna.in/details/5969568911?utm_medium=api&utm_source=8ffbad5e |
| `5983734064` | Data Analyst | Smiths Detection | 2026-12-01T07:05:49Z | https://www.adzuna.in/details/5983734064?utm_medium=api&utm_source=8ffbad5e |
| `5989783492` | Data Analyst | India’s first online school | 2026-12-04T22:07:50Z | https://www.adzuna.in/details/5989783492?utm_medium=api&utm_source=8ffbad5e |
| `5987239980` | Data Analyst | ascendion | 2026-12-03T09:43:44Z | https://www.adzuna.in/details/5987239980?utm_medium=api&utm_source=8ffbad5e |
| `5972370915` | Data Analyst | Gururo | 2026-11-20T09:33:51Z | https://www.adzuna.in/details/5972370915?utm_medium=api&utm_source=8ffbad5e |
| `5982300432` | Data Analyst | IBM | 2026-11-29T09:41:51Z | https://www.adzuna.in/details/5982300432?utm_medium=api&utm_source=8ffbad5e |
| `5964774530` | Data Analyst | Fam | 2026-11-13T22:20:16Z | https://www.adzuna.in/details/5964774530?utm_medium=api&utm_source=8ffbad5e |
| `6000805227` | Data Analyst | Kyndryl | 2026-12-12T12:46:17Z | https://www.adzuna.in/details/6000805227?utm_medium=api&utm_source=8ffbad5e |
| `6002220974` | Data Analyst | Target | 2026-12-13T12:48:43Z | https://www.adzuna.in/details/6002220974?utm_medium=api&utm_source=8ffbad5e |
| `6001461608` | Data Analyst | Cisco | 2026-12-12T22:34:04Z | https://www.adzuna.in/details/6001461608?utm_medium=api&utm_source=8ffbad5e |
| `6002218969` | Data Analyst | Cisco | 2026-12-13T12:45:28Z | https://www.adzuna.in/details/6002218969?utm_medium=api&utm_source=8ffbad5e |
| `5972408749` | Data Analyst | Aditi Tech Consulting Private Limited | 2026-11-20T09:41:04Z | https://www.adzuna.in/details/5972408749?utm_medium=api&utm_source=8ffbad5e |
| `5979238099` | Data Analyst | Zimmer Biomet | 2026-11-26T12:42:37Z | https://www.adzuna.in/details/5979238099?utm_medium=api&utm_source=8ffbad5e |
| `5995666089` | Data Analyst | Danaher Corporation | 2026-12-09T12:44:10Z | https://www.adzuna.in/details/5995666089?utm_medium=api&utm_source=8ffbad5e |
| `6000804540` | Data Analyst | Insight Global | 2026-12-12T12:46:12Z | https://www.adzuna.in/details/6000804540?utm_medium=api&utm_source=8ffbad5e |
| `5996767200` | Senior Data Analyst | Smiths Detection | 2026-12-10T07:20:23Z | https://www.adzuna.in/details/5996767200?utm_medium=api&utm_source=8ffbad5e |
| `5987233012` | Sr. Data Analyst | Time Hack Consulting | 2026-12-03T09:40:21Z | https://www.adzuna.in/details/5987233012?utm_medium=api&utm_source=8ffbad5e |
| `5988869393` | Senior Data Analyst | Eurofins GSC IT DC | 2026-12-04T07:24:41Z | https://www.adzuna.in/details/5988869393?utm_medium=api&utm_source=8ffbad5e |
| `5996252513` | Data Analyst II | MiQ | 2026-12-09T22:13:58Z | https://www.adzuna.in/details/5996252513?utm_medium=api&utm_source=8ffbad5e |
| `5997996462` | Senior Data Analyst | Scripbox | 2026-12-10T20:50:04Z | https://www.adzuna.in/details/5997996462?utm_medium=api&utm_source=8ffbad5e |
| `5991319463` | Data Analyst- Finance | Paytm | 2026-12-05T22:11:21Z | https://www.adzuna.in/details/5991319463?utm_medium=api&utm_source=8ffbad5e |
| `5986177203` | (Senior) Data Analyst | Euromonitor | 2026-12-02T18:18:10Z | https://www.adzuna.in/details/5986177203?utm_medium=api&utm_source=8ffbad5e |
| `5970531286` | Senior Data Analyst | Noora Health | 2026-11-18T22:11:44Z | https://www.adzuna.in/details/5970531286?utm_medium=api&utm_source=8ffbad5e |
| `5994548741` | Senior Data Analyst | 7-Eleven Global Solution Center – India | 2026-12-08T18:22:15Z | https://www.adzuna.in/details/5994548741?utm_medium=api&utm_source=8ffbad5e |
| `5973111570` | AI Data Analyst | Rockwell Automation | 2026-11-20T22:34:58Z | https://www.adzuna.in/details/5973111570?utm_medium=api&utm_source=8ffbad5e |
| `5990723811` | Senior Data Analyst | Epsilon | 2026-12-05T12:41:12Z | https://www.adzuna.in/details/5990723811?utm_medium=api&utm_source=8ffbad5e |
| `5987462482` | Senior Data Analyst | Target | 2026-12-03T12:43:48Z | https://www.adzuna.in/details/5987462482?utm_medium=api&utm_source=8ffbad5e |
| `5964494066` | Clinical Data Analyst | HyrHub | 2026-11-13T18:33:17Z | https://www.adzuna.in/details/5964494066?utm_medium=api&utm_source=8ffbad5e |
| `5983333533` | DATA ANALYST L3 | Wipro | 2026-11-30T18:17:20Z | https://www.adzuna.in/details/5983333533?utm_medium=api&utm_source=8ffbad5e |
| `6000814523` | Sr. Data Analyst | Stanley Black and Decker | 2026-12-12T12:47:34Z | https://www.adzuna.in/details/6000814523?utm_medium=api&utm_source=8ffbad5e |
| `6000805333` | Clinical Data Analyst II | Labcorp | 2026-12-12T12:46:18Z | https://www.adzuna.in/details/6000805333?utm_medium=api&utm_source=8ffbad5e |
| `5975254354` | Blockchain Reference Data Analyst | Lukka | 2026-11-22T22:25:15Z | https://www.adzuna.in/details/5975254354?utm_medium=api&utm_source=8ffbad5e |
| `5964782207` | Finance and Strategy Data Analyst | Stripe | 2026-11-13T22:28:07Z | https://www.adzuna.in/details/5964782207?utm_medium=api&utm_source=8ffbad5e |
| `5988869388` | BI/Data Analyst - Power Platform | Eurofins GSC IT DC | 2026-12-04T07:24:41Z | https://www.adzuna.in/details/5988869388?utm_medium=api&utm_source=8ffbad5e |
| `5993508417` | Data Analyst-IDI-CSR COE | Sattva Consulting | 2026-12-07T22:08:56Z | https://www.adzuna.in/details/5993508417?utm_medium=api&utm_source=8ffbad5e |
| `6001429083` | Senior Analyst/Associate - Data Analyst | Future Standard | 2026-12-12T22:10:19Z | https://www.adzuna.in/details/6001429083?utm_medium=api&utm_source=8ffbad5e |
| `5967974292` | Business Analyst Data Analyst JobID JC0015828 | WLEN WorldJobs LLP | 2026-11-16T22:16:20Z | https://www.adzuna.in/details/5967974292?utm_medium=api&utm_source=8ffbad5e |
| `5996926719` | Lead, Digital Governance and IT Data Analyst | Schneider Electric | 2026-12-10T09:55:36Z | https://www.adzuna.in/details/5996926719?utm_medium=api&utm_source=8ffbad5e |
| `5993596793` | Data Operation Analyst | Acme Services Private Limited | 2026-12-08T00:28:53Z | https://www.adzuna.in/details/5993596793?utm_medium=api&utm_source=8ffbad5e |
| `5972595057` | Data Analyst and Auditor Support - Environment Health and Safety | 3M | 2026-11-20T12:35:39Z | https://www.adzuna.in/details/5972595057?utm_medium=api&utm_source=8ffbad5e |
