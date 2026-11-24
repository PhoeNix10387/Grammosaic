export type CardRef = {
  id: string;
  database: string;
  name: string;
  description: string;
  path: string;
  sha256: string;
};
export type Manifest = {
  schema: "source-variable-catalog-v1" | "foundation-variable-catalog-v1";
  evidence_fingerprint: string;
  lexical_sha256: string;
  cards: CardRef[];
  files: Record<string, string>;
};
