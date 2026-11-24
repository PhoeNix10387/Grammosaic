import { expect, it } from "vitest";
import type { components } from "../../shared/api/generated";
import { wideSites, wideSiteValue, wideSiteCoordinates } from "./wideMap";
type S = components["schemas"];
// Synthetic boundary fixtures; no model preparation or scientific estimates.
const rows = Array.from({ length: 3 }, (_, i) => ({
  row_id: `row-${i}`,
  language_id: "L",
  language_name: "Language",
  society_id: `S${i}`,
  society_longitude: 20,
  society_latitude: 10,
  Y: "0",
  X: i === 1 ? 1.234567 : 0,
}));
const review = () =>
  ({
    languages: [
      {
        language_id: "L",
        eligible: true,
        inclusion: "mixed",
        eligible_societies: 1,
      },
    ],
    pairs: rows.map((r, i) => ({
      language_id: "L",
      society_id: r.society_id,
      common_usable: i !== 2,
      contribution_eligible: i === 0,
      cells: { X: { status: "usable", usable: true } },
    })),
  }) as unknown as S["ValueAvailabilityReview"];
it("counts M common labels for sectors, while eligibility follows separate M flags and raw zero stays usable", () => {
  const authority = review(),
    original = structuredClone(authority);
  const sites = wideSites(rows, authority);
  expect(sites.map((s) => s.fraction)).toEqual([0.5, 0.5, 0]);
  expect(sites.map((s) => s.pair.contribution_eligible)).toEqual([
    true,
    false,
    false,
  ]);
  expect(sites[1].language.inclusion).toBe("mixed");
  expect(wideSiteValue(sites[0], "X", [], true)).toMatchObject({
    label: "0",
    value: 0,
  });
  expect(wideSiteValue(sites[1], "X", [], true)).toMatchObject({
    label: "1.235",
    value: 1.234567,
  });
  expect(wideSiteValue(sites[1], "X", [], false).label).toBe("1.234567");
  expect(authority).toEqual(original);
});
it("unknown validity remains unknown, duplicate observations do not increase the society denominator, and conflicting coordinates are not guessed", () => {
  const authority = review();
  authority.pairs[1].common_usable = null;
  authority.pairs[1].cells.X = {
    status: "multiple_original_observations",
    usable: null,
  };
  const sites = wideSites(
    [
      ...rows,
      {
        ...rows[1],
        row_id: "duplicate-observation",
        society_longitude: 22,
        X: 4,
      },
    ],
    authority,
  );
  expect(sites).toHaveLength(3);
  expect(sites.every((s) => s.completeSocieties === null)).toBe(true);
  expect(sites[1].fraction).toBeNull();
  expect(wideSiteValue(sites[1], "X", [], true).label).toBe("多个原观察，未确定");
  expect(wideSiteCoordinates(sites[1])).toBeUndefined();
});
it("Y-only without pairing uses saved language coordinates and not-applicable eligibility", () => {
  const authority = {
    pairs: [
      {
        language_id: "L",
        society_id: null,
        common_usable: true,
        contribution_eligible: null,
        cells: { Y: { status: "usable", usable: true } },
      },
    ],
    languages: [
      {
        language_id: "L",
        eligible: null,
        inclusion: "not_applicable",
        eligible_societies: null,
      },
    ],
  } as unknown as S["ValueAvailabilityReview"];
  const [site] = wideSites(
    [
      {
        row_id: "unpaired",
        language_id: "L",
        society_id: null,
        language_latitude: 0,
        language_longitude: 0,
        Y: "0",
      },
    ],
    authority,
  );
  expect(site.pair.contribution_eligible).toBeNull();
  expect(wideSiteCoordinates(site)).toEqual({ latitude: 0, longitude: 0 });
  expect(site.language.inclusion).toBe("not_applicable");
  expect(() =>
    wideSites(
      [{ row_id: "x", language_id: "different", society_id: null }],
      authority,
    ),
  ).toThrow("不一致");
});
