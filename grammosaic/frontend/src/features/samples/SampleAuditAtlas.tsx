import { useMemo, useState } from "react";
import { geoNaturalEarth1 } from "d3-geo";
import { useObjectRead } from "../../shared/useObjectRead";
import { basemapPaths, readBasemap } from "./basemap";
import "./basemap.css";

type Place = "language" | "society";
type Point = {
  id: string;
  selected: boolean;
  label: string;
  path: string[];
  positions: Partial<Record<Place, [number, number]>>;
};
export type Atlas = { nodes: Record<string, string>; points: Point[] };

function Locations({
  atlas,
  onChoose,
}: {
  atlas: Atlas;
  onChoose: (ids: string[]) => void;
}) {
  const [side, setSide] = useState<Place>("language");
  const projection = useMemo(
    () =>
      geoNaturalEarth1().fitExtent(
        [
          [7, 7],
          [553, 260],
        ],
        { type: "Sphere" },
      ),
    [],
  );
  const background = useObjectRead("sample-basemap", readBasemap);
  const land = useMemo(
    () =>
      background.value ? basemapPaths(background.value, projection) : null,
    [background.value, projection],
  );
  const hasBoth =
    atlas.points.some((p) => p.positions.language) &&
    atlas.points.some((p) => p.positions.society);
  const actual =
    !hasBoth && atlas.points.some((p) => p.positions.society)
      ? "society"
      : side;
  const locations = new Map<
    string,
    { x: number; y: number; included: string[]; names: string[]; total: number }
  >();
  let unplaced = 0;
  for (const p of atlas.points) {
    const point = p.positions[actual];
    const xy = point && projection(point);
    if (!xy) {
      if (p.selected) unplaced++;
      continue;
    }
    const key = point.join(",");
    const location = locations.get(key) ?? {
      x: xy[0],
      y: xy[1],
      included: [],
      names: [],
      total: 0,
    };
    location.total++;
    if (p.selected) {
      location.included.push(p.id);
      location.names.push(p.label);
    }
    locations.set(key, location);
  }
  return (
    <div
      className="audit-map"
      data-sparse={atlas.points.filter((p) => p.selected).length <= 8}
    >
      <header>
        {hasBoth ? (
          <select
            aria-label="地图位置"
            value={actual}
            onChange={(e) => setSide(e.target.value as Place)}
          >
            <option value="language">语言位置</option>
            <option value="society">社会位置</option>
          </select>
        ) : (
          <strong>{actual === "language" ? "语言位置" : "社会位置"}</strong>
        )}
        <small>
          {[...locations.values()].filter((l) => l.included.length).length}{" "}
          处地点{unplaced > 0 && "，另有 " + unplaced + " 条无法定位"}
        </small>
      </header>
      <svg viewBox="0 0 560 268" aria-label="选中记录的地理分布">
        {land && (
          <>
            <path d={land.land} className="basemap-land" />
            <path d={land.lakes} className="basemap-lakes" />
          </>
        )}
        {[...locations].map(([key, p]) => (
          <circle key={key} cx={p.x} cy={p.y} r="2.5" className="audit-muted" />
        ))}
        {[...locations].map(
          ([key, p]) =>
            p.included.length > 0 && (
              <g
                key={key}
                className="audit-pick"
                tabIndex={locations.size < 100 ? 0 : undefined}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onChoose(p.included);
                  }
                }}
                role="button"
                aria-label={
                  p.names[0] + " 所在位置的 " + p.included.length + " 条"
                }
                onClick={() => onChoose(p.included)}
              >
                <title>
                  {p.names.slice(0, 3).join("、")}（此处选中 {p.included.length}{" "}
                  / {p.total}）
                </title>
                <circle
                  cx={p.x}
                  cy={p.y}
                  r={Math.min(7, 3.2 + Math.log2(p.included.length))}
                />
              </g>
            ),
        )}
      </svg>
      {background.error && <small>底图加载失败，仍按经纬度显示位置。</small>}
      <small>有色点为选中记录。点选地点可查看同一位置的记录。</small>
    </div>
  );
}

type Branch = {
  id: string;
  selected: number;
  total: number;
  children: Map<string, Branch>;
};
function BranchList({
  nodes,
  branches,
  depth,
  onChoose,
}: {
  nodes: Atlas["nodes"];
  branches: Map<string, Branch>;
  depth: number;
  onChoose: (id: string) => void;
}) {
  return (
    <ul>
      {[...branches.values()]
        .filter((b) => b.selected > 0)
        .sort(
          (a, b) =>
            b.selected - a.selected || nodes[a.id].localeCompare(nodes[b.id]),
        )
        .map((branch) => (
          <li key={branch.id}>
            <div>
              {branch.children.size > 0 ? (
                <details>
                  <summary>{nodes[branch.id]}</summary>
                  <BranchList
                    nodes={nodes}
                    branches={branch.children}
                    depth={depth + 1}
                    onChoose={onChoose}
                  />
                </details>
              ) : (
                <span>{nodes[branch.id]}</span>
              )}
              <button
                onClick={() => onChoose(branch.id)}
                title={"查看 " + nodes[branch.id] + " 下的记录"}
                aria-label={"选取 " + nodes[branch.id] + " 分支"}
              >
                {branch.selected} / {branch.total}
              </button>
            </div>
          </li>
        ))}
    </ul>
  );
}

function Lineages({
  atlas,
  countLabel,
  onChoose,
}: {
  atlas: Atlas;
  countLabel: string;
  onChoose: (lineage: string) => void;
}) {
  const forest = new Map<string, Branch>();
  let unknown = 0;
  for (const point of atlas.points) {
    if (!point.path.length && point.selected) unknown++;
    let level = forest;
    for (const id of point.path) {
      const branch: Branch = level.get(id) ?? {
        id,
        selected: 0,
        total: 0,
        children: new Map(),
      };
      branch.total++;
      if (point.selected) branch.selected++;
      level.set(id, branch);
      level = branch.children;
    }
  }
  return (
    <div className="audit-lineages">
      <header>
        <strong>Glottolog 谱系</strong>
        <small>{countLabel}</small>
      </header>
      {unknown > 0 && (
        <small>{unknown} 条记录没有完整分类路径，仍计入选区。</small>
      )}
      <BranchList
        nodes={atlas.nodes}
        branches={forest}
        depth={0}
        onChoose={onChoose}
      />
    </div>
  );
}

export function SampleAuditAtlas({
  atlas,
  countLabel,
  selectMembers,
  selectLineage,
}: {
  atlas: Atlas;
  countLabel: string;
  selectMembers: (ids: string[]) => void;
  selectLineage: (id: string) => void;
}) {
  return (
    <section className="audit-atlas" aria-label="地理和谱系">
      <Locations atlas={atlas} onChoose={selectMembers} />
      <Lineages atlas={atlas} countLabel={countLabel} onChoose={selectLineage} />
    </section>
  );
}
