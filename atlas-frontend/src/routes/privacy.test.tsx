import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import { PrivacyPage, privacyLanguage } from "./privacy";
import { validatePrivacyPolicy } from "@/lib/privacy/config.mjs";
import { inactivityDuration } from "@/lib/privacy/copy";
import { publishedPrivacyFixture } from "@/test/privacy-fixture";

afterEach(cleanup);

describe("public privacy document", () => {
  it("shows draft status and unresolved deployment facts with the real operator contact", () => {
    render(<PrivacyPage config={validatePrivacyPolicy()} language="en" />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Privacy policy");
    expect(screen.getByRole("status")).toHaveTextContent("not a published privacy policy");
    expect(screen.getByRole("status")).toHaveTextContent("Hosting provider and country");
    expect(screen.getAllByRole("link", { name: "yuri@korsakovgroup.com" })[0]).toHaveAttribute("href", "mailto:yuri@korsakovgroup.com");
    expect(screen.getByText(/Korsakov Atlas is operated by IURII KORSAKOV/)).toBeInTheDocument();
    expect(screen.queryByText(/365 days/)).toBeNull();
  });

  it("renders approved synthetic facts, exact inactivity duration and expiry limitations", () => {
    render(<PrivacyPage config={validatePrivacyPolicy(publishedPrivacyFixture())} language="en" />);
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByText("TEST FIXTURE host")).toBeInTheDocument();
    expect(screen.getByText("2 days")).toBeInTheDocument();
    expect(screen.getByText(/it is not a promise that every copy is physically erased/)).toBeInTheDocument();
    expect(screen.queryByText("Awaiting confirmation")).toBeNull();
  });

  it("serves Russian text and working language URLs without requiring a trip or JavaScript", () => {
    render(<PrivacyPage config={validatePrivacyPolicy()} language="ru" />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Политика конфиденциальности");
    expect(screen.getByRole("main")).toHaveAttribute("lang", "ru");
    expect(screen.getByRole("link", { name: "English" })).toHaveAttribute("href", "/privacy?lang=en");
    expect(screen.getByRole("link", { name: "Русский" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("status")).toHaveTextContent("политика ещё не опубликована");
    expect(inactivityDuration(172800, "ru")).toBe("2 дня");
  });

  it("escapes policy configuration as text, including strings that look like scripts or attributes", () => {
    const payload = '</p><script>alert("policy")</script><img src=x onerror=alert(1)>';
    const fixture = publishedPrivacyFixture();
    fixture.hosting.provider = payload;
    fixture.dataRetention.en = payload;
    const config = validatePrivacyPolicy(fixture);
    const html = renderToStaticMarkup(<PrivacyPage config={config} language="en" />);
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
    expect(html).not.toContain("<img");
    const { container } = render(<PrivacyPage config={config} language="en" />);
    expect(container.querySelectorAll("script,img")).toHaveLength(0);
    expect(screen.getAllByText(payload)).toHaveLength(2);
  });

  it("accepts only the supported language selector", () => {
    expect(privacyLanguage({ lang: "ru", token: "not-a-route-field" })).toEqual({ lang: "ru" });
    expect(privacyLanguage({ lang: ["ru"] })).toEqual({ lang: "en" });
    expect(privacyLanguage({ lang: "javascript:alert(1)" })).toEqual({ lang: "en" });
  });
});
