# The case study, in plain English

**What's the problem?** A company with 20 doctor's offices has to check its money records every month. It makes sure the books, the bank, payroll, and bills all agree, then explains to the bosses how the month went. People do this by hand. It takes days, and mistakes hide easily.

**What did I build?** Two programs that do the checking for them.
- The first lines up what insurance companies *should* have paid with what they *did* pay, and names every difference.
- The second checks all the company's records against each other, finds problems, explains the month, guesses the future, and writes a report.

**What did it find?** I hid 12 problems on purpose in made-up data. It found all 12 and didn't cry wolf once. For example:
- A day of patient charges that never made it into the books ($11,634).
- A rent bill that was added late ($18,000).
- A check typed wrong by $36. The program even guessed *why*: two numbers were swapped.
- A deposit of $8,246 that never reached the bank.
- The company set aside $156K more for insurance denials than it actually needed.

**Why is it built carefully?**
- It points out problems but never fixes them by itself, and never moves money.
- Running it twice gives the exact same answer.
- Three different people must sign off a forecast.
- Private information is hidden from people who shouldn't see it.

**What's honest about it?** The data is made up, and I hid the problems myself, so the real test is still ahead. One forecast was off by 8.5% because it didn't know flu season was ending.

**What's next?** Trying it at two real clinics, with their permission, to see what it finds in real life and how much time it saves.
