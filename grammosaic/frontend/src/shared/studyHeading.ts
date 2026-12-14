/** Both desk and reading windows keep the full wording in the title attribute. */
export function studyHeading(text: string) {
  if (text.length <= 40) return text;
  return text.match(/^.{6,36}?(?=[。？！!?\n])/u)?.[0] ?? text;
}
