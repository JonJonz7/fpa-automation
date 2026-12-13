# This whole project, in plain English

Written so a 4th grader can follow it. Each part says what it is, why it matters, and how this project does it.

## The story

Imagine a group of 20 doctor's offices owned by one company. Every day patients visit, insurance companies pay (or don't pay), workers get paid, and bills from suppliers arrive. All of that money gets written down in different places:

- **The books** (the "ledger"): the company's main diary of money in and money out.
- **The bank**: where the money actually is.
- **Payroll**: how much each worker was paid.
- **Supplier bills**: what the company owes for things like gloves and rent.
- **The billing system**: what each patient visit was charged.

Once a month, someone has to check that all these places **agree with each other**. Then they explain to the bosses how the month went compared with **the plan** (the "budget"). That is a lot of careful, boring checking. Mistakes hide in it.

**This project does all of that checking and math by itself, in about ten seconds.** When it finds a problem, it says what it is, where it is, and who should fix it. It never fixes anything by itself. A person always decides.

## The parts

**1. Reading the files.** The program opens the same messy files a real company gets: book exports from QuickBooks, payroll lists, bills, and bank statements in three formats banks really use. If a file's columns change (someone renamed one), it refuses that file and keeps using the last good copy. Then it raises its hand so someone can ask for a fixed file.

**2. Checking that everything agrees (the "controls").** Think of these as 13 safety checks:

| Check | What it asks, simply |
|---|---|
| C01 | Does every entry in the books balance? (Money out of one place must equal money into another.) |
| C02 | Did every patient visit charge make it into the books? (One day's charges went missing. It caught that.) |
| C03 | Does payroll in the books match what workers were actually paid? |
| C04 | Did anyone sneak an entry in after the month was "closed"? (A rent bill was added 12 days late. It caught that.) |
| C05 | When one part of the company charges another part, do both sides write down the same amount? ($5,000 was missing. Caught.) |
| C06 | If someone changes how money is grouped, does the report show what moved? |
| C07 | Does the money in the books match the money in the bank? (It caught a lost $8,246 deposit, a bounced check, a missing bank fee, a check typed wrong by $36, and a check nobody cashed for five months.) |
| C08 | Does the list of unpaid bills match the "bills owed" total in the books? |
| C09 | Was any bill entered twice? Did anyone change where a supplier gets paid without double-checking? (Both happened. Both were caught.) |
| C10 | Did any number jump a lot from last month? If so, the person in charge of it has to explain why. |
| C11 | Once the plan is "locked," can anyone change it? (No. If they try, it keeps the locked plan and tells the boss.) |
| C12 | When shared costs are split between offices, does the math ever divide by zero? (It never does.) |
| S01 | Did a file arrive in the wrong shape? |

**3. Explaining the month.** The program compares what happened with the plan. Revenue was $2.42M more than planned. It splits that into reasons: more patient visits (+$1.40M), a slightly different mix of insurance companies (−$3K), and prices and everything else (+$1.02M). The three pieces add up exactly.

**4. Following a number back to where it came from.** Ask "why was North's rent too high in March?" The program points to the exact line in the exact file: an $18,000 rent bill entered late. That's called a "drill."

**5. Guessing the future (the forecast).** The program guesses the next few months from recent months. Every guess is saved and can never be changed. If new information arrives, it makes a *new* guess (version 2) and keeps the old one. Later it checks how good each guess was. The December guess was off by 4.5%. The March guess was off by 8.5%, because flu season ended and the guess didn't know that.

**6. How much cash will we have?** The program looks 13 weeks ahead. It starts from the money really in the bank, adds money insurance companies will pay (based on how long each usually takes), and subtracts payroll and bills. The lowest point is $3.56M, so the company won't run short.

**7. Writing the summary.** The program writes short sentences for the bosses. Before any sentence is used, a checker makes sure every number in it was really calculated. If a number was made up, the sentence is thrown away. Each sentence also says where its numbers came from.

**8. Who is allowed to do what.**
- The person who makes a forecast can't approve it. A second person reviews it and a third person approves it.
- Some people can't see workers' names or bank account numbers.
- Everything anyone does is written in a log that shows if someone erases or changes it.

**9. The report.** Everything ends up in one Excel workbook, with a page that lists every file used and its fingerprint.

## Words you might see

| Word | Meaning |
|---|---|
| Ledger / books | The company's diary of money |
| Reconcile | Check two records of the same money and explain any difference |
| Budget | The plan made before the year started |
| Variance | The difference between what happened and the plan |
| Forecast | A careful guess about the future |
| Accrual | Writing down a cost before the bill is paid |
| Control | A safety check |
| AP (accounts payable) | Bills the company still owes |
| Deposit in transit | Money written in the books that the bank hasn't shown yet |
| Outstanding check | A check written but not cashed yet |
| 835 | The file an insurance company sends to say what it paid |
| BAI2 / camt.053 | The two common file types banks send statements in |
| WAPE | How far off a guess was, as a percent |

## What it does NOT do

- It does not use real company data. All data is made up, with problems hidden on purpose so we can see if it finds them.
- It does not move money, pay bills, or fix the books. People do that.
- It has not been tested in a real company yet.
