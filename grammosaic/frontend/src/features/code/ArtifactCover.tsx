import { useState } from "react";
import type { CodeArtifact } from "../../shared/api/code";
import { Icon, type IconName } from "../../shared/Icon";
import "./artifact-cover.css";

/** Only image elements request an SVG display copy. The saved URL still names the original. */
export function artifactImageSource(url: string, mediaType: string) {
  return mediaType === "image/svg+xml" ? url + "?preview=true" : url;
}

/** Reuse the saved image; native views keep a symbol without loading their data. */
export function ArtifactCover({
  artifact,
  icon = "chart",
}: {
  artifact?: CodeArtifact;
  icon?: IconName;
}) {
  const [failed, setFailed] = useState<string>();
  const image = artifact &&
    ["image/png", "image/jpeg", "image/webp", "image/svg+xml"].includes(artifact.media_type)
      ? artifact
      : undefined;
  const identity = image && `${image.url}:${image.sha256}`;
  const unavailable = identity != null && failed === identity;
  return (
    <span
      className="artifact-cover"
      data-image={Boolean(image) || undefined}
      title={unavailable ? "缩略图未能加载，可打开原产物查看" : undefined}
    >
      {image && !unavailable ? (
        <img
          key={identity}
          src={artifactImageSource(image.url, image.media_type)}
          alt=""
          loading="lazy"
          decoding="async"
          onError={() => setFailed(identity)}
        />
      ) : (
        <Icon name={icon} size={22} />
      )}
      {unavailable && <span className="artifact-cover-unavailable">预览未加载</span>}
    </span>
  );
}
