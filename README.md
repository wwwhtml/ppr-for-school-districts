# MBOX Redaction Tool for School Districts

**A free, simple tool that helps school districts redact email archives for public records requests: student names, email addresses, ID numbers and birth dates, removed in minutes instead of weeks.**

No subscriptions. No cloud uploads. No AI services. Just one Python script that runs on your own computer. 
Coded by Claude AI, after several days of back-and-forths.

---

## Table of Contents

1. [Why This Exists](#why-this-exists)
2. [What It Does](#what-it-does)
3. [What It Does Not Do](#what-it-does-not-do)
4. [What You Need](#what-you-need)
5. [Quick Start](#quick-start)
6. [Getting Your Files Ready](#getting-your-files-ready)
7. [First Run: The Setup Walkthrough](#first-run-the-setup-walkthrough)
8. [Every Run After That](#every-run-after-that)
9. [How It Works](#how-it-works)
10. [Your Results](#your-results)
11. [Reviewing Before You Release](#reviewing-before-you-release)
12. [Tips for the Best Results](#tips-for-the-best-results)
13. [Troubleshooting and FAQ](#troubleshooting-and-faq)
14. [Privacy and Security](#privacy-and-security)
15. [Contributing](#contributing)
16. [Disclaimer](#disclaimer)

---

## Why This Exists

When a public records request comes in for email, someone at the district has to go through every message and black out private information before it can be released. Student names, student email addresses, ID numbers, birth dates... it adds up fast.

For a single request, that can mean **thousands of emails** and **days or weeks of staff time**. The other options are expensive e-discovery software or outside vendors, and most districts can't easily budget for either.

This tool was built to do the repetitive part of that work automatically, so your staff can spend their time on the careful review that only a person can do.

**It's shared freely in the hope that it saves other school districts time and money.** 💙

---

## What It Does

You give it `.mbox` email files (the standard export format from Google Vault, Google Takeout, Thunderbird and others). It gives you back **redacted copies**, plus a report of anything that needs a human look.

| It finds... | ...and replaces it with |
|---|---|
| Names of staff and students from your lists | `[NAME REDACTED]` |
| Every email address at your district's domain | `[EMAIL REDACTED]` |
| Student ID numbers (School, District, State) | `[ID REDACTED]` |
| Student birth dates | `[DOB REDACTED]` |
| Phone numbers *(optional)* | `[PHONE REDACTED]` |

It looks everywhere it reasonably can: the **From/To/Cc lines**, **subject lines**, **message text**, **quoted replies**, **forwarded emails**, **text attachments** (such as `.csv` or `.txt`), and even **attachment file names** like `Jane_Doe_IEP.pdf`.

**Highlights:**

- ✅ **Works for any district.** The first run asks for your district's details and remembers them.
- ✅ **Nothing to install** beyond Python itself.
- ✅ **Private.** Everything stays on your computer.
- ✅ **Fast.** Thousands of emails in under a minute on a typical laptop.
- ✅ **Safe for your originals.** It only ever writes new copies.
- ✅ **Honest about what it's unsure of.** It writes a review report instead of guessing.

---

## What It Does Not Do

Being clear about this matters, because records requests have real consequences.

- ❌ **It does not redact inside attachments** such as PDFs, Word documents or images. It lists every one of them in the report so you can handle them separately.
- ❌ **It cannot catch every name.** Nicknames, misspellings, and people who aren't in your lists (a parent, a sibling, a student without an account) can slip through. The report helps you find many of these.
- ❌ **It does not make legal decisions.** What must be withheld differs by state and by situation. Your records officer or legal counsel makes the final call.

> 👉 **Always have a person review the output before anything is released.**

---

## What You Need

| What | Details |
|---|---|
| **Python 3.8 or newer** | Already on most Macs and Linux machines. On Windows, install it free from [python.org](https://www.python.org/downloads/) and tick **"Add Python to PATH"** during install. |
| **Your `.mbox` files** | The email you need to redact (see [Getting Your Files Ready](#getting-your-files-ready)). |
| **A people list (CSV)** *(strongly recommended)* | A spreadsheet of staff and students. It can be the user export from Google Workspace or Microsoft 365, an export from your Student Information System (SIS), or both. |

That's it. No other software, accounts or internet connection is required.

---

## Quick Start

**1. Download this repository.** Click the green **Code** button → **Download ZIP**, then unzip it. Or, if you use Git:

```bash
git clone <this-repository-url>
```

**2. Open a terminal in the folder.**

- **Mac:** open Terminal, type `cd ` (with a space), drag the folder into the window, and press Enter.
- **Windows:** open the folder, click the address bar, type `cmd`, and press Enter.

**3. Run the tool.**

```bash
python3 redact_mbox.py
```

> On Windows, use `py redact_mbox.py` or `python redact_mbox.py`.

**4. Answer the setup questions.** The tool walks you through everything, one screen at a time.

That's all. 🎉

---

## Getting Your Files Ready

### Your email files (`.mbox`)

Most districts on Google Workspace use one of these:

- **Google Vault:** create a matter, search the mailbox(es) in question, and export the results in **MBOX** format.
- **Google Takeout:** export a single account's Mail as MBOX.

Put all the `.mbox` files for one request into **one folder**. Subfolders are fine: the tool searches the folder you choose **and every folder inside it**, so a Vault export can be used just as it is. (It skips its own `redacted` output folders, so it never processes the same mail twice.)

### Your people list (CSV)

Only **first name** and **last name** are required. Everything else is optional. **An empty column or an empty cell simply means "nothing to redact"**, so staff rows can leave the ID and birth date columns blank.

| Column | Required? | The tool also recognizes |
|---|---|---|
| First Name | ✅ Yes* | Given Name, Student First Name |
| Last Name | ✅ Yes* | Family Name, Surname, Student Last Name |
| Email Address | Recommended | Email, Primary Email, Student Email |
| Org Unit Path | Optional | Org Unit, OU *(helps tell students from staff)* |
| Role | Optional | User Type, Account Type |
| Preferred Name | Optional | Nickname, Goes By *(catches nicknames!)* |
| School ID | Optional | Student Number, Student ID, Local ID |
| District ID | Optional | District Student ID |
| State ID | Optional | SSID, SASID, State Student ID, STN |
| Birth Date | Optional | Date of Birth, DOB |

\* *Or a single "Full Name" column, written as "Last, First" or "First Last".*

See [`users_sample.csv`](users_sample.csv) for an example with every column.

**Using two files is completely fine.** A common setup is:

- 📄 your **Google/Microsoft user export** (names and emails for staff and students), plus
- 📄 an **SIS export** (student names, IDs and birth dates).

Add both during setup and the tool combines them.

> ⚠️ **Excel warning:** opening a CSV in Excel and saving it can quietly damage it. Long IDs turn into `7.71209E+09`, and dates get reformatted. Whenever possible, export straight from your Admin console or SIS and give that file to the tool without opening it in Excel. The tool detects and warns about damaged IDs.

---

## First Run: The Setup Walkthrough

The first time you run the tool, it explains what it does and then asks a few questions. Press **Enter** to accept any suggested answer shown in `[brackets]`.

| Step | What it asks | Example |
|---|---|---|
| 1 | Your district's name | `Example Unified School District` |
| 2 | Your email domain(s) | `example.org` |
| 3 | A separate student domain, if you have one | `students.example.org` |
| 4 | Your student email format | *First 2 letters + last name + digits* → `jadoe23` |
| 5 | Your people list(s) | It shows which columns it found so you can confirm |
| 6 | Whose names to redact | Everyone, or students only |
| 7 | Words to never redact on their own | School and town names, like `Lincoln` |
| 8 | Optional extras | IDs, birth dates, outside emails, phone numbers |

A few of these deserve a quick explanation:

**Student email format.** If student addresses contain the student's name (like `jadoe23@...`), the tool can work out last names from addresses it sees, which catches students who are missing from your list. You can test it with an example address and it shows you what it would learn.

**Whose names to redact.** Staff names in their work role are often public record, while student names are protected under FERPA. Choose what fits your state's rules and your counsel's advice.

**Words to never redact.** If a student's last name is *Lincoln* and you have *Lincoln Elementary*, you don't want the school name wiped out everywhere. Words in this list are only redacted as part of a full name, so *"Amy Lincoln"* still becomes `[NAME REDACTED]`.

Your answers are saved in a small file called `district_config.json` next to the script.

---

## Every Run After That

Each time you start the tool, it shows your saved settings **before doing anything**, so you can make sure they're still right:

```
  SAVED SETTINGS - please check before continuing
  ----------------------------------------------------------------
  District            : Example Unified School District
  District domain(s)  : example.org
  Student email format: First 2 letters of first name + last name + digits
  Names redacted      : everyone (staff + students)

  People lists:
    /Users/records/redactor/users.csv
      2,431 people (2,105 students)
      IDs: School ID 2,105, District ID (no column), State ID 2,105
      Birth dates: 2,105 (month/day/year)

  Redact student IDs  : yes (IDs under 6 characters only when labeled)
  Redact birth dates  : yes
  Outside emails      : left visible
  Phone numbers       : left visible

  [C] Continue with these settings   [E] Edit settings   [Q] Quit
```

- **C** carries on.
- **E** opens a menu where you can change just one section.
- **Q** quits.

Then you point it at your folder, confirm, and let it run.

**For IT staff:** you can also run it directly, with no menus:

```bash
python3 redact_mbox.py /path/to/folder        # a folder and all its subfolders
python3 redact_mbox.py inbox.mbox             # one file
python3 redact_mbox.py /path/to/folder -y     # skip the confirmation screens
python3 redact_mbox.py --setup                # change settings
```

---

## How It Works

The tool makes **two passes** over your email:

```mermaid
flowchart LR
    A[Your .mbox files] --> B[Pass 1: Learn names]
    C[Your people CSV] --> B
    B --> D[Pass 2: Redact]
    D --> E[Redacted .mbox copies]
    D --> F[Review report]
```

### Pass 1: Learning names

Before changing anything, it builds a list of names to look for from three places:

1. 📄 **Your CSV files:** first, last and preferred names.
2. ✉️ **Email headers:** a line like `"Jane Doe" <jdoe@yourdistrict.org>` teaches it the name *Jane Doe*. Group names like "All Staff" are ignored.
3. 🔤 **Student email addresses:** using your format, `jadoe23` gives the last name *Doe*.

Names learned anywhere are redacted **everywhere**, in every mailbox in the run.

### Pass 2: Redacting

Then it goes through every message and applies these rules.

**Email addresses.** Every address at your district's domain is replaced, including inside links and in the hidden technical headers. Outside addresses (Gmail and so on) are left alone unless you choose otherwise.

**Names.** Names are matched carefully so that everyday words stay readable:

| Situation | Example | Result |
|---|---|---|
| Full name | `Jaylen Okonkwo`, `Okonkwo, Jaylen` | Redacted |
| First name alone | `Hi Jaylen,` | Redacted |
| Last name alone (capitalized) | `the Okonkwo family` | Redacted |
| A name that's also a common word, after a greeting or title | `Thanks Will,` / `Mrs. Brown` | Redacted |
| The same common word used normally | `Will you bring the forms?` | Left alone ✅ |

**Student IDs.** The tool redacts IDs that **exactly match** the ones in your list, with or without leading zeros. Short IDs (under 6 characters by default) could clash with ZIP codes or years, so those are only redacted when a label like *"ID"* or *"#"* comes right before them.

**Birth dates.** Emails are full of dates, so the tool only redacts a date when it's clearly a birth date:

- ✅ A birth-related word is in the same sentence: *"DOB: 12/08/2014"*, *"born March 3, 2013"*
- ✅ It matches a student's birth date **and** that same student is named or ID'd in the email
- ➖ Any other date (meetings, deadlines, events) is left alone

**Phone numbers** *(optional).* US-format numbers are replaced, except the ones you list to keep, such as school front desks.

---

## Your Results

Every run gets its own new folder, so nothing is ever overwritten:

```
your-folder/
├── inbox.mbox                           ← your original (never changed)
└── redacted/
    └── run_20261208_142305/
        ├── inbox_redacted.mbox          ← the redacted copy
        ├── review_report.txt            ← read this first!
        ├── review_items.csv             ← every flagged item, one per row
        └── UNREDACTED_needs_manual_redaction/   ← only if something failed
```

**About that last folder:** if a message ever can't be processed, it is **kept out** of the redacted file and placed here instead, clearly labeled. Nothing unredacted sneaks into your output quietly.

---

## Reviewing Before You Release

The review report is your checklist. It includes:

- 📊 **Counts** of everything redacted
- 📎 **Attachments** that were not scanned (PDFs, Word files, images)
- 🔍 **Possible missed names:** capitalized words right after *"Hi"*, *"Dear"* or *"Thanks"*, or after *"student"*, *"son"* or *"daughter"*, that weren't in your lists
- 🎂 **Possible birth dates** where a student was only partly identified
- 🏠 **Street addresses** that were seen (most will be school addresses)
- 🔤 **Names that are also common words** (*Will, Grace, Brown...*), so you can search for them

A suggested review routine:

1. Read `review_report.txt`.
2. Work through `review_items.csv` (it opens in Excel or Google Sheets).
3. Redact each listed attachment with your PDF or Office tools.
4. Spot-check a sample of messages in the redacted files. Thunderbird with the *ImportExportTools NG* add-on can open `.mbox` files.
5. Confirm with your records officer or counsel before release.

---

## Tips for the Best Results

- 💡 **Include a Preferred Name column.** It's the easiest way to catch nicknames like *Jay* for *Jaylen*.
- 💡 **Add your SIS export**, not just the Google user list. It includes students who don't have email accounts.
- 💡 **List your school and town names** under *words to never redact*.
- 💡 **Do a test run** on one small mailbox first and read the report. It's the quickest way to tune your settings.
- 💡 **Missed a name?** Add the person to your CSV and run again. Each run is a fresh copy.

---

## Troubleshooting and FAQ

**"python3: command not found" on Windows**
Use `py redact_mbox.py` or `python redact_mbox.py`.

**The tool didn't recognize my CSV columns.**
Choose **E (Edit settings) → People lists**, pick your file, and match the columns by number.

**A common word is being redacted everywhere.**
Add it to **Words never to redact**.

**I see warnings about `1.23E+09`.**
Your ID column was damaged by Excel. Re-export the file and don't open it in Excel before using it.

**Drag-and-drop of a folder path doesn't work.**
Type the path instead, or remove any quotes around it.

**Does it send my data anywhere?**
No. It works entirely offline. See [Privacy and Security](#privacy-and-security).

**Can it redact PDFs and Word documents?**
Not currently. It lists every attachment for manual review. Contributions are welcome!

**How long does it take?**
On a typical laptop, roughly 5,000 emails per minute, depending on message size and the length of your people list.

---

## Privacy and Security

- 🔒 **Everything runs locally.** No internet connection is used, and nothing is uploaded.
- 🔒 **Your originals are never modified.** Only new copies are written.
- 🔒 **Your people list is sensitive.** It contains student names, IDs and birth dates. Store it securely, don't commit it to Git, and delete it when the job is done.
- 🔒 **Never commit real data to this repository.** Keep `.mbox` files, CSVs, `district_config.json` and the `redacted/` folders out of Git. A `.gitignore` like this helps:

```gitignore
*.mbox
*.csv
!users_sample.csv
district_config.json
redacted/
```

---

## Contributing

This project exists to help schools, and improvements from other districts are very welcome! 🙌

- 🐛 **Found a bug?** Open an issue describing what happened (please use made-up data, never real student information).
- 💡 **Have an idea?** Open an issue to discuss it.
- 🛠️ **Want to help build?** Pull requests are appreciated. Ideas that would help many districts:
  - Redacting inside PDF and Word attachments
  - More student email format presets
  - Support for other SIS export formats
  - Translations of the on-screen text

If this tool saved your district time, a ⭐ on the repository helps other districts find it.

---

## Disclaimer

This tool is provided **as-is**, free of charge, to help school districts with public records work. It **assists** with redaction but does not guarantee that all private information has been removed, and it is **not legal advice**. Laws about what must be withheld or released differ by state. Always have a qualified person review the output before anything is released.

---

<p align="center"><i>Imagine the hours we'd save if we all shared. 🏫</i></p>
