# Test a habit

Does one habit change something in your body? On **Experiments → Test a habit** you write the
habit in your own words, choose one result, and live with the habit on some days and without it
on others. After 32 days you get one of three answers.

| Answer | What it means |
|---|---|
| **It changed** | The days with the habit were different. Chance alone would give a difference this large in at most 1 of 20 tests, and the page says how often for yours. |
| **No clear difference** | The difference is small enough to be chance. The page says what size of difference the test could have shown. A smaller one can still be there. |
| **Not enough days** | Fewer than 6 counted days with a value on one side. The page lists the parts that lacked days. |

Do not test medicines, a treatment, or anything a doctor told you to do.

## How it is fair

- **You choose the result before the start, and it cannot be changed.** Looking at many results and
  keeping the best one finds something in almost any 32 days.
- **Chance draws the order.** The 32 days are 16 parts of 2 days, 8 with the habit and 8 without,
  with at most 9 changes. So one side lasts 2, 4 or 6 days in a row. 3,794 orders fit this rule, and
  each is equally likely. Nobody can choose the good days for one side, not even without noticing.
- **The first day, and the first day after each change, is not counted.** What you did the day before
  still works in your body. 22 to 26 days are counted.
- **The answer compares your order with all the others.** The server works out the difference between
  the two averages, then the difference every other order would have given on the same days. "It
  changed" needs a difference that at most 5% of the orders reach.
- **No numbers before the end.** If you could look every day and stop at a good moment, chance alone
  would soon give you one. While the test runs you see the day and how many days count.
- **Days you did not manage stay in.** Mark them with "I did not manage it today". They are shown and
  counted: leaving out the hard days would make the habit look better than it is.
- **One device.** With two watches, the one with the most days is used for the whole test. The
  numbers of two devices are never mixed.

The days follow your time zone and the hour your day begins. The answer is worked out once: when the
first value of a later day has arrived, at most two days after the end. It is stored with the version
of the rule (`habit-1`) and does not change afterwards. One test runs at a time. A stopped test gives no answer.

## How often it is wrong, and what it can find

Measured with made-up days. The size is in standard deviations (SD): how much your own days usually
differ from their average. If your resting heart rate moves by about 3 bpm from day to day, 1.5 SD
are 4.5 bpm. The form shows this size for each result, worked out from your own last weeks.

| Your days | False "It changed" | Found in 8 of 10 tests | "Not enough days" |
|---|---|---|---|
| Each day by itself | 5.2% | 1.3 SD | 0% |
| Days resemble the day before | 4.8–5.1% | 1.5–1.6 SD | 0% |
| … with a slow trend | 5.1–5.2% | 1.5–1.7 SD | 0% |
| … with a weekly rhythm | 4.8% | 1.6–1.7 SD | 0% |
| … with 10% of the days missing | 4.7–5.2% | 1.6–1.7 SD | 0% |
| … with 30% of the days missing | 4.2% | 1.8 SD | 12% |
| … with trend, rhythm and 10% missing | 5.0–5.4% | 1.7–1.8 SD | 0% |

The false share cannot be above 5% on average, whatever your days look like, because the order is
drawn. The small steps above 5% are the limited number of made-up tests. Run it yourself with
`python -m scripts.habit_test_simulation`.

## What it cannot say

- **Nothing about small effects.** 32 days find a large difference. A smaller one is often missed, and
  then the answer is "No clear difference" although there is one.
- **Nothing about slow effects.** A habit that needs weeks to work does not show in sides of 2 to 6
  days. For this reason weight is not offered as a result.
- **Nothing about why.** You know which side a day is on. If you also go to bed earlier on those days,
  the test sees both together.
- **Nothing about other people,** and nothing about you in another season.
- **Nothing medical.** Blood sugar is not offered, because people act on it on medical advice.

## Your words stay with you

The habit is stored in your database. It is in your export and in your backup. It is not written to
the logs and not sent to a language model, local or in the cloud.

The API is in [v2 read API](api/v2-read-api.md#experiments-and-agents).
