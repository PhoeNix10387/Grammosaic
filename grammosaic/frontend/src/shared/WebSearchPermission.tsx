export function WebSearchPermission({
  enabled, available = true, locked, saving, notice, change,
}: {
  enabled: boolean;
  available?: boolean;
  locked?: boolean;
  saving?: boolean;
  notice?: string;
  change: (enabled: boolean) => void;
}) {
  const hint = !available ? "当前服务未开放网页搜索"
    : saving ? "正在保存本研究的网页搜索设置"
    : notice ? notice
    : locked ? "当前操作结束后可以更改本研究的网页搜索设置"
    : "允许助手按需搜索公开网页。关闭后仍可查阅本地文献和已保存的资料。";
  return (
    <button type="button" className="web-permission" role="switch"
      aria-label="允许本研究搜索公开网页" aria-checked={available && enabled}
      disabled={!available || locked || saving} title={hint}
      onClick={() => change(!enabled)}>
      <span aria-hidden="true" />
      {!available ? "网页搜索未开放" : saving ? "正在保存" : "网页搜索"}
    </button>
  );
}
