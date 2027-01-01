import packagedFont from "@fontsource/noto-serif-sc/files/noto-serif-sc-chinese-simplified-600-normal.woff2?url";
import license from "@fontsource/noto-serif-sc/LICENSE?raw";

// Use a fixed release asset. Neither the original document's CSS nor hidden
// characters from its attachments may cross into a reader's copy as a font.
export async function loadExportFont(): Promise<string> {
  try {
    const response = await fetch(packagedFont, {
      mode: "same-origin", credentials: "omit", redirect: "error", signal: AbortSignal.timeout(15000),
    });
    if (!response.ok) return "";
    const bytes = await response.arrayBuffer();
    if (new DataView(bytes).getUint32(0) !== 0x774f4632) return ""; // wOF2
    return await new Promise<string>((resolve) => {
      const reader = new FileReader();
      reader.onloadend = () => resolve(typeof reader.result === "string" ? reader.result : "");
      reader.readAsDataURL(new Blob([bytes], { type: "font/woff2" }));
    });
  } catch {
    // Keep the edition available even when a release asset cannot be fetched.
    return "";
  }
}

export function downloadDocument(html: string, font: string) {
  if (!font || !/[\u2e80-\u9fff\uf900-\ufaff\uff01-\uff60]/.test(html)) return html;
  const end = html.indexOf("</head>");
  if (end < 0) return html;
  const style = "<style>/*" + license + "*/\n" +
    "@font-face{font-family:'Noto Serif SC';src:url(" + font + ") format('woff2');" +
    "unicode-range:U+2E80-9FFF,U+F900-FAFF,U+FF01-FF60}" +
    'body{font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC","Noto Serif SC",system-ui,sans-serif}' +
    'code,pre{font-family:"Noto Serif SC",monospace}</style>';
  return html.slice(0, end) + style + html.slice(end);
}
