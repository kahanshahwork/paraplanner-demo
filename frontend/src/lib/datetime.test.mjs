// node src/lib/datetime.test.mjs
//
// WHAT THIS GUARDS. Every screen in the app shows IST (Indian Standard Time),
// not whatever zone the PC happens to be set to — see the comment at the top
// of datetime.js for why. The instants below are chosen so that their UTC
// calendar day and their IST calendar day DISAGREE: a regression back to
// reading the local/host clock (new Date#getFullYear, or a formatter with no
// explicit timeZone) would flip "Today" to "Yesterday" and 00:05 to 18:35,
// which is exactly the class of bug this file exists to catch, on a host
// whose own zone is not IST — this sandbox's happens to already be IST, which
// is precisely why the assertions are hand-computed, not derived from it.
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { parse, dayKey, timeOf, timeOfSec, dateOf, longDateOf, hourOf, stamp, stampWithSeconds,
        dayLabel, whenShort, groupByDay } =
  await import(pathToFileURL(join(here, "datetime.js")).href);

let pass = 0, fail = 0;
const check = (name, cond, detail = "") => {
  if (cond) pass++; else fail++;
  console.log((cond ? "  ok   " : "  FAIL ") + name + (!cond && detail ? "  — " + detail : ""));
};

console.log("\n-- parse: a stamp with no zone is read as UTC, not local");
check("no zone -> UTC", parse("2026-01-15T18:35:00").getTime() === parse("2026-01-15T18:35:00Z").getTime());
check("a Date passes through", parse(new Date("2026-01-15T18:35:00Z")) instanceof Date);
check("junk is null", parse("not a date") === null && parse("") === null && parse(null) === null);

console.log("\n-- every clock reading is IST, 5:30 ahead of UTC, even across midnight");
// 18:35 UTC + 5:30 = 00:05 the NEXT calendar day in IST.
check("time rolls into IST, not shown as the UTC hour", timeOf("2026-01-15T18:35:00Z") === "00:05");
check("the date rolls over with it", dateOf("2026-01-15T18:35:00Z") === "16 Jan 2026");
check("the full stamp agrees with both", stamp("2026-01-15T18:35:00Z") === "16 Jan 2026, 00:05");

console.log("\n-- dayKey groups by the IST calendar day, not the UTC one");
// These two instants are on DIFFERENT UTC calendar days (16th and 15th) but
// the SAME IST calendar day (16th, 05:40 and 01:00 respectively).
check("dayKey is the IST day", dayKey("2026-01-16T00:10:00Z") === "2026-01-16");
check("a UTC-previous-day instant still keys to today's IST day",
      dayKey("2026-01-15T19:30:00Z") === "2026-01-16");

console.log("\n-- dayLabel: Today/Yesterday follow IST midnight, not UTC midnight");
const now = new Date("2026-01-16T00:10:00Z");                     // IST: 16 Jan, 05:40
check("same IST day as now is Today, despite a different UTC date",
      dayLabel("2026-01-15T19:30:00Z", now) === "Today");
check("one IST day earlier is Yesterday",
      dayLabel("2026-01-14T19:00:00Z", now) === "Yesterday");
check("within the week: a weekday name, no year",
      dayLabel("2026-01-11T19:00:00Z", now) === "Monday 12 Jan");
check("over a week, same year: no year shown",
      dayLabel("2026-01-01T10:00:00Z", now) === "1 Jan");
check("a different year: the year is shown",
      dayLabel("2024-06-01T10:00:00Z", now) === "1 Jun 2024");
check("nothing to parse is Undated", dayLabel("", now) === "Undated" && dayLabel(null, now) === "Undated");

console.log("\n-- whenShort: the one-liner used in lists and cards");
check("today, short", whenShort("2026-01-15T19:30:00Z", now) === "Today, 01:00");
check("yesterday, short", whenShort("2026-01-14T19:00:00Z", now) === "Yesterday, 00:30");
check("further back falls to the full stamp", whenShort("2026-01-01T10:00:00Z", now) === stamp("2026-01-01T10:00:00Z"));

console.log("\n-- groupByDay: two UTC-different, IST-same instants land in one group");
const items = [{ at: "2026-01-16T00:10:00Z" }, { at: "2026-01-15T19:30:00Z" }];
const groups = groupByDay(items, (i) => i.at, now);
check("one group, not two", groups.length === 1, JSON.stringify(groups.map((g) => g.key)));
check("the group is keyed and labelled as today", groups[0].key === "2026-01-16" && groups[0].label === "Today");
check("both items are in it, in the order given", groups[0].items.length === 2
      && groups[0].items[0].at === items[0].at && groups[0].items[1].at === items[1].at);

console.log("\n-- longDateOf / hourOf: the topbar's own clock is IST too");
check("long date rolls over with the IST day, same as dateOf",
      longDateOf("2026-01-15T18:35:00Z") === "Friday, 16 January 2026");
check("hourOf reads the IST hour, not this device's",
      hourOf("2026-01-15T18:35:00Z") === 0        // 18:35 UTC = 00:05 IST
      && hourOf("2026-01-15T08:00:00Z") === 13     // 08:00 UTC = 13:30 IST
      && hourOf("2026-01-15T01:00:00Z") === 6);    // 01:00 UTC = 06:30 IST
check("hourOf defaults to now when given nothing", Number.isInteger(hourOf()) && hourOf() >= 0 && hourOf() < 24);

console.log("\n-- timeOfSec / stampWithSeconds: for telling close-together events apart");
check("seconds included, still IST", timeOfSec("2026-01-15T18:35:09Z") === "00:05:09");
check("the full stamp agrees", stampWithSeconds("2026-01-15T18:35:09Z") === "16 Jan 2026, 00:05:09");

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
