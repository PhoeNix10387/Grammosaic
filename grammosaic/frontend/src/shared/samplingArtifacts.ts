export function memberFile(name: string) {
  return name.endsWith(".draws.csv")
    ? name.slice(0, -".draws.csv".length) + ".members.csv"
    : null;
}

export function samplingTableTitle(
  name: string,
  files?: readonly { name: string }[] | null,
) {
  const members = memberFile(name);
  if (members && files?.some((item) => item.name === members))
    return "各轮抽样结果";
  if (
    name.endsWith(".members.csv") &&
    files?.some((item) => memberFile(item.name) === name)
  )
    return "抽样成员表";
  return undefined;
}
