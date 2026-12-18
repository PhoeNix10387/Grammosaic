import type { components } from "../../../shared/api/generated";
type S = components["schemas"];

/** Synthetic contract fixture: shared node, internal language, absent ancestor and unknown records. */
export function classificationFixture(narrow = false): S["ExplorationClassificationTopology"] {
  const node = (
    id: string,
    name: string,
    parent: string | null,
    ancestorOnly = false,
    level: string | null = null,
  ) => ({
    id,
    glottocode: id,
    parent_id: parent,
    name,
    ancestor_only: ancestorOnly,
    level,
  });
  const language = (
    id: string,
    name: string,
    node: string | null,
    state: S["ClassificationLanguage"]["state"] = "mapped",
  ) => ({
    language_id: id,
    object_key: `original:${id}`,
    name,
    glottocode: node,
    node_id: node,
    state,
    missing_node_ids: state === "incomplete_path" ? ["absent-parent"] : [],
  });
  const languages = narrow
    ? [language("L0", "Original zero", "branch")]
    : [
        language("L0", "Original zero", "branch"),
        language("L1", "Original one", "branch"),
        language("L2", "Internal record", "internal"),
        language("L3", "Dialect record", "dialect"),
        language("L4", "Fragment record", "fragment", "incomplete_path"),
        language("L5", "No code", null, "missing_glottocode"),
        language("L6", "Node absent", null, "node_not_found"),
      ];
  return {
    read_assets_id: "synthetic-read-assets",
    glottolog_source: { snapshot: "synthetic-glottolog", version: "synthetic" },
    glottolog_table_content_id: "synthetic-languoids",
    language_count: languages.length,
    unknown_language_count: narrow ? 0 : 3,
    nodes: narrow
      ? [
          node("root", "Source family", null, true, "family"),
          node("branch", "Shared classification", "root"),
        ]
      : [
          node("root", "Source family", null, true, "family"),
          node("branch", "Shared classification", "root"),
          node("internal", "Internal language", "branch", false, "language"),
          node("dialect", "Original dialect", "internal", false, "dialect"),
          node("fragment", "Detached classification", "absent-parent"),
          node("above-gap", "Above missing ancestor", null, true),
        ],
    edges: narrow
      ? [{ parent_id: "root", child_id: "branch" }]
      : [
          { parent_id: "root", child_id: "branch" },
          { parent_id: "branch", child_id: "internal" },
          { parent_id: "internal", child_id: "dialect" },
        ],
    display_root_ids: narrow ? ["root"] : ["root", "fragment", "above-gap"],
    missing_node_ids: narrow ? [] : ["absent-parent"],
    languages,
  };
}
