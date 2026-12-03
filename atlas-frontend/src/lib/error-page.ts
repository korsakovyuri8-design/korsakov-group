export function renderErrorPage(acceptLanguage = ""): string {
  const choices = acceptLanguage.split(",").map((part, index) => {
    const [tag = "", ...options] = part.trim().toLowerCase().split(";");
    const quality = options.find((option) => option.trim().startsWith("q="));
    return { language: tag.split("-")[0] ?? "", q: quality ? Number(quality.trim().slice(2)) : 1, index };
  }).filter((choice) => ["en", "ru"].includes(choice.language) && choice.q > 0 && choice.q <= 1)
    .sort((a, b) => b.q - a.q || a.index - b.index);
  const language = choices[0]?.language === "ru" ? "ru" : "en";
  const copy = language === "ru" ? {
    title: "Не удалось загрузить страницу",
    detail: "Попробуйте обновить страницу или вернуться на главную.",
    retry: "Попробовать снова", home: "На главную",
  } : {
    title: "This page didn't load",
    detail: "Something went wrong on our end. You can try refreshing or head back home.",
    retry: "Try again", home: "Go home",
  };
  return `<!doctype html>
<html lang="${language}">
  <head>
    <meta charset="utf-8" />
    <title>${copy.title}</title>
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <style>
      body { font: 15px/1.5 system-ui, -apple-system, sans-serif; background: #fafafa; color: #111; display: grid; place-items: center; min-height: 100vh; margin: 0; padding: 1.5rem; }
      .card { max-width: 28rem; width: 100%; text-align: center; padding: 2rem; }
      h1 { font-size: 1.25rem; margin: 0 0 0.5rem; }
      p { color: #4b5563; margin: 0 0 1.5rem; }
      .actions { display: flex; gap: 0.5rem; justify-content: center; flex-wrap: wrap; }
      a, button { padding: 0.5rem 1rem; border-radius: 0.375rem; font: inherit; cursor: pointer; text-decoration: none; border: 1px solid transparent; }
      .primary { background: #111; color: #fff; }
      .secondary { background: #fff; color: #111; border-color: #d1d5db; }
    </style>
  </head>
  <body>
    <div class="card">
      <h1>${copy.title}</h1>
      <p>${copy.detail}</p>
      <div class="actions">
        <button class="primary" onclick="location.reload()">${copy.retry}</button>
        <a class="secondary" href="/">${copy.home}</a>
      </div>
    </div>
  </body>
</html>`;
}
