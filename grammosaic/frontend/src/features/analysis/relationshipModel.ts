import type {
  RelationshipInput,
  RelationshipResult,
  RelationshipSpecification,
} from "../../shared/api/relationships";

export const additiveContract = "wide-additive-binary-relationship-v3" as const;
export type AdditiveInputValue = RelationshipInput["value"];
export type AdditiveResultValue = RelationshipResult["value"];

export function predictorIds(specification: RelationshipSpecification) {
  return specification.terms.map((term) => term.variable_id);
}
