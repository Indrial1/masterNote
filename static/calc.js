// masterNote grade logic. Works in the browser (window.MNCalc) and in Node (module.exports) for tests.
(function (root) {
  "use strict";

  // German grading: the final grade keeps only the first decimal, the rest is cut off (not rounded).
  function truncate1(x) {
    return Math.floor(x * 10 + 1e-9) / 10;
  }

  function label(g) {
    if (g == null) return "";
    if (g <= 1.5) return "sehr gut";
    if (g <= 2.5) return "gut";
    if (g <= 3.5) return "befriedigend";
    if (g <= 4.0) return "ausreichend";
    return "nicht bestanden";
  }

  const passed = (c) => !(c.graded && c.grade != null && c.grade > 4.0);
  const hasGrade = (c) => c.graded && c.grade != null && c.grade <= 4.0 && c.credits > 0;

  function weighted(list) {
    let cp = 0, sum = 0;
    for (const c of list) { cp += c.credits; sum += c.credits * c.grade; }
    return { credits: cp, sum: sum, avg: cp > 0 ? sum / cp : null };
  }

  // Summary for any list of courses (whole program or one area)
  function summarize(courses) {
    const done = courses.filter((c) => c.status === "done");
    const planned = courses.filter((c) => c.status === "planned");
    const current = weighted(done.filter(hasGrade));
    const projected = weighted(courses.filter(hasGrade)); // done + planned with an expected grade
    return {
      earned: done.filter(passed).reduce((s, c) => s + c.credits, 0),
      earnedUngraded: done.filter((c) => !c.graded).reduce((s, c) => s + c.credits, 0),
      plannedCredits: planned.reduce((s, c) => s + c.credits, 0),
      gradedDoneCredits: current.credits,
      current: current.avg,
      currentSum: current.sum,
      projected: projected.avg,
      projectedCredits: projected.credits,
      // graded credits still to come (those decide the final grade)
      openGradedCredits: planned.filter((c) => c.graded).reduce((s, c) => s + c.credits, 0),
      failed: courses.filter((c) => !passed(c)).length,
    };
  }

  // Average needed in all still-open graded credits to end up at `target` (or better).
  // With truncation, "2.4" means anything below 2.5.
  function needed(summary, target, truncate) {
    const R = summary.openGradedCredits;
    if (target == null || !(R > 0)) return null;
    const G = summary.gradedDoneCredits;
    const S = summary.currentSum;
    const limit = truncate ? target + 0.1 : target;
    const need = (limit * (G + R) - S) / R;
    let state = "ok";
    if (need < 1.0 || (truncate && need <= 1.0)) state = "impossible";
    else if (need > 4.0) state = "safe";
    return { value: need, strict: truncate, state: state, openCredits: R };
  }

  function compute(data) {
    const s = data.settings || {};
    const courses = (data.courses || []).map((c) => Object.assign({}, c, {
      credits: Number(c.credits) || 0,
      grade: c.grade == null || c.grade === "" ? null : Number(c.grade),
    }));
    const total = summarize(courses);
    const fmt = (x) => (x == null ? null : s.truncate ? truncate1(x) : Math.round(x * 100) / 100);
    const areas = (data.areas || []).map((a) => {
      const sum = summarize(courses.filter((c) => c.area_id === a.id));
      return Object.assign({}, a, { summary: sum });
    });
    return {
      total: total,
      areas: areas,
      final: fmt(total.current),
      finalProjected: fmt(total.projected),
      totalCredits: Number(s.total_credits) || 120,
      needed: needed(total, s.target == null ? null : Number(s.target), !!s.truncate),
    };
  }

  const api = { compute, summarize, needed, truncate1, label };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.MNCalc = api;
})(this);
