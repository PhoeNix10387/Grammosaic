// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { CodeArtifact } from "../../shared/api/code";
import { ArtifactCover } from "./ArtifactCover";

afterEach(cleanup);
const artifact: CodeArtifact = {
  name: "figure.svg", url: "/api/saved/figure.svg", sha256: "original",
  media_type: "image/svg+xml", size: 100, origin: "execution",
};

it("uses the saved image and makes failure visible without losing the parent action", () => {
  const {container, rerender} = render(<ArtifactCover artifact={artifact}/>);
  expect(container.querySelector("img")?.getAttribute("src")).toBe(artifact.url + "?preview=true");
  fireEvent.error(container.querySelector("img")!);
  expect(screen.getByText("预览未加载")).toBeTruthy();
  rerender(<ArtifactCover artifact={{...artifact,url:"/api/saved/new.svg",sha256:"new"}}/>);
  expect(container.querySelector("img")?.getAttribute("src")).toBe("/api/saved/new.svg?preview=true");
  expect(screen.queryByText("预览未加载")).toBeNull();
});

it("does not load native view JSON or HTML as an image", () => {
  const {container, rerender} = render(<ArtifactCover artifact={{...artifact,media_type:"application/json"}}/>);
  expect(container.querySelector("img")).toBeNull();
  rerender(<ArtifactCover artifact={{...artifact,media_type:"text/html"}}/>);
  expect(container.querySelector("img")).toBeNull();
});
