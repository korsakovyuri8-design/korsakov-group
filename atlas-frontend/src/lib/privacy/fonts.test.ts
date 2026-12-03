// @vitest-environment node
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";

describe("same-origin font assets", () => {
  it("keeps official binaries and licenses intact and removes automatic Google Fonts requests", () => {
    const root = readFileSync("src/routes/__root.tsx", "utf8");
    const css = readFileSync("public/fonts/atlas-fonts.css", "utf8");
    const manifest = JSON.parse(readFileSync("public/fonts/SOURCES.json", "utf8")) as { files: Array<{ file: string; sha256: string; source_url: string }> };
    expect(root).not.toMatch(/fonts\.(googleapis|gstatic)\.com/);
    expect(root).toContain("/fonts/atlas-fonts.css");
    expect(css).not.toMatch(/url\(https?:/);
    for (const asset of manifest.files) {
      const data = readFileSync(`public/fonts/${asset.file}`);
      expect(data.subarray(0, 4).toString()).toBe("wOF2");
      expect(createHash("sha256").update(data).digest("hex")).toBe(asset.sha256);
      expect(asset.source_url).toMatch(/^https:\/\/fonts\.gstatic\.com\//);
      expect(css).toContain(`/fonts/${asset.file}`);
    }
    for (const family of ["instrumentsans", "jetbrainsmono", "newsreader"]) {
      expect(readFileSync(`public/fonts/${family}-OFL.txt`, "utf8")).toContain("SIL OPEN FONT LICENSE");
    }
    const faces = Array.from(css.matchAll(/@font-face\s*\{([^}]+)\}/g), (match) => match[1]!);
    for (const [family, styles] of [
      ["Instrument Sans", [["normal", "400"], ["normal", "500"], ["normal", "600"]]],
      ["JetBrains Mono", [["normal", "400"], ["normal", "500"]]],
      ["Newsreader", [["normal", "400"], ["italic", "400"]]],
    ] as const) {
      for (const [style, weight] of styles) expect(faces.some((face) => face.includes(`font-family: '${family}'`) && face.includes(`font-style: ${style};`) && face.includes(`font-weight: ${weight};`))).toBe(true);
    }
  });
});
