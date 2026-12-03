import { describe, expect, it } from "vitest";
import { renderErrorPage } from "./error-page";

describe("catastrophic SSR fallback", () => {
  it("selects Russian or English without reflecting raw headers", () => {
    expect(renderErrorPage("ru-RU, en;q=0.5")).toContain('lang="ru"');
    expect(renderErrorPage("en-US, ru;q=0.5")).toContain('lang="en"');
    expect(renderErrorPage("ru;q=0, en")).toContain('lang="en"');
    expect(renderErrorPage('ru-<script>PRIVATE</script>')).not.toContain("PRIVATE");
  });
});
