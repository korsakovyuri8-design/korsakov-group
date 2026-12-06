import type { Language } from "@/lib/atlas/i18n";

type PrivacyCopy = {
  title: string;
  home: string;
  language: string;
  effective: string;
  draftTitle: string;
  draftBody: string;
  awaiting: string;
  pending: Record<string, string>;
  operatorTitle: string;
  operatorBody: string;
  contact: string;
  dataTitle: string;
  data: Array<{ title: string; body: string }>;
  processingTitle: string;
  processing: string[];
  storageTitle: string;
  storage: string[];
  hostingTitle: string;
  host: string;
  country: string;
  servicesTitle: string;
  servicesIntro: string;
  servicesUnverified: string;
  links: string;
  securityTitle: string;
  security: string[];
  retentionTitle: string;
  inactivity: string;
  expiry: string;
  backups: string;
  deletionTitle: string;
  deletion: string[];
  contactTitle: string;
  contactBody: string;
};

export const privacyCopy: Record<Language, PrivacyCopy> = {
  en: {
    title: "Privacy policy",
    home: "Open Atlas",
    language: "Policy language",
    effective: "Effective date",
    draftTitle: "Review draft — not a published privacy policy",
    draftBody: "The operator has not approved this policy for publication. The text below describes the prepared release. Its deployment and retention details still need confirmation. This draft cannot be used as the app’s published privacy policy.",
    awaiting: "Awaiting confirmation",
    pending: {
      approval: "Operator approval",
      "effective-date": "Effective date",
      "inactivity-period": "Trip inactivity period",
      hosting: "Hosting provider and country",
      "retention-and-deletion": "Retention and deletion of server records, including usage events and security records",
      backups: "Backup retention and deletion",
      "external-services": "Services enabled in the deployed release",
    },
    operatorTitle: "Who operates Atlas",
    operatorBody: "Korsakov Atlas is operated by IURII KORSAKOV, an individual, under the Korsakov Group brand. This policy covers the Atlas website and its Android application.",
    contact: "Privacy and deletion requests",
    dataTitle: "What Atlas processes and why",
    data: [
      { title: "Travel documents and plans", body: "Text you paste, PDF confirmations and photos or screenshots of confirmations you select, text shared into Atlas and plans you enter are sent to the Atlas server to understand your trip. They can contain names, booking references, transport and hotel details, places, dates, times and other personal details included in the document. Atlas uses the extracted facts to show your itinerary and identify planning gaps." },
      { title: "Trip access and device settings", body: "A random access key connects this browser to its trip. Atlas also uses your selected language and browser time zone. You do not need to create a personal account to use this version." },
      { title: "Service usage", body: "Atlas records views of public transfer guides and clicks on partner links to understand use of those pages and links. These records contain the route, provider, link placement, permitted campaign parameters, an event identifier and time. The event records do not include your ticket text or trip access key." },
      { title: "Network and security information", body: "The services handling a network request receive its IP address and technical request information. Atlas uses the client IP address in server memory to limit abusive requests. These entries can remain until the server process restarts. Hosting or network providers may also process request information as described below." },
    ],
    processingTitle: "What happens to an imported document",
    processing: [
      "Atlas extracts text from the PDF you select and parses submitted text on its server. Text in a photo, screenshot or scanned PDF is recognised by software running on the Atlas server itself; the Android app first downscales a photo and re-encodes it without location tags or other metadata. Atlas does not connect to your email inbox.",
      "Document contents are not sent to an external AI model unless you choose “Read with AI” for that one document. This option appears only where the operator has switched it on and only after Atlas could not read the document itself. The document text is then passed once to the AI model connected to the Atlas server, and only facts literally present in the document are added to your trip.",
      "In the Android app, trip reminders are optional and are worked out on your phone from saved trips; no push service is used. Buttons that open a map, directions, a flight-status search, your calendar or the share menu hand only that entry’s address, flight number, time or the short text you share to the app you choose, which handles it under its own terms. When the operator has connected a flight data service, “Check flight status” asks the Atlas server, which sends that flight’s number and date — no name and no booking reference — to the service and shows its answer without saving it. A ticket photo taken from inside Atlas is held in a private temporary file and deleted after import.",
      "The web import does not retain the complete submitted text as a raw document, and it does not save the uploaded PDF as a separate file. It does store the extracted booking facts, source hashes and evidence text needed to explain those facts. Information taken from a document therefore remains part of the trip until it is deleted under the rules below.",
    ],
    storageTitle: "What stays on your device",
    storage: [
      "Browser storage holds the trip access key, language choice and the last saved trip snapshot for offline viewing. The saved snapshot can contain personal trip details; it does not add the original PDF or full submitted document. Atlas also stores limited campaign attribution and page-view deduplication state for its own usage events.",
      "Anyone with the trip access key can access that trip. Keep your device and key private. Clearing browser data or uninstalling can remove your access and local copy; it does not itself request deletion of server records. Offline copies can be out of date and remain on a disconnected device until cleared or until the app detects that access has expired.",
    ],
    hostingTitle: "Where server data is processed",
    host: "Hosting provider",
    country: "Server country or countries",
    servicesTitle: "External services",
    servicesIntro: "The following services are used for the purposes described here. A service receiving a request also receives technical information necessary for the connection.",
    servicesUnverified: "OSRM is present in the prepared code. The complete list of services enabled for publication still needs deployment verification.",
    links: "Partner sites open when you choose a link. A partner URL may contain a fixed affiliate or campaign identifier. Atlas does not add your trip access key, ticket text or booking dates to these links. Once you open a partner site, that provider handles your visit and any information you submit under its own privacy policy. Atlas may receive a commission if you book through an affiliate link.",
    securityTitle: "Transport and access protection",
    security: [
      "The public Atlas website and app communicate with the Atlas server over HTTPS. Server-side trip access uses a hash of the access key. The local trip snapshot and any notes you type on the Trip page are browser storage, not end-to-end encrypted storage; notes are not sent to the server and are removed when you delete the trip here.",
      "This release serves its fonts from the Atlas website itself. Its current map view does not request external map tiles or device GPS location. An explicitly requested road-route calculation uses the service listed above.",
    ],
    retentionTitle: "Retention and expiry",
    inactivity: "Trip access expires after this period without server activity",
    expiry: "Using the trip on the server renews this period. Expiry stops the key from granting access; it is not a promise that every copy is physically erased at that exact moment. Expired trip cleanup is triggered by access and cache-cleanup paths. This release has no separate scheduled sweep guaranteeing removal of every inactive trip at the expiry time. Usage-event records are not covered by the trip inactivity timer.",
    backups: "Backups",
    deletionTitle: "Deleting your trip",
    deletion: [
      "While you can access your trip, open Profile → Delete trip and confirm. After a successful server response, Atlas clears the ordinary trip records and their derived data as well as the access key and saved snapshot on that device. If deletion fails, access is retained so you can reconnect and try again.",
      "Deleting a trip does not cancel bookings with travel providers. Genuine provider transaction or obligation records may need to be retained separately, as described in the retention details above. Copies saved on other devices are not remotely erased.",
      "If you no longer have access, or want to ask about retained information, contact the operator below. Explain what you want removed and provide enough information to identify the trip. Do not email passport scans, payment-card details or your trip access key; the operator can agree a suitable way to identify the records.",
    ],
    contactTitle: "Questions, corrections and requests",
    contactBody: "Contact IURII KORSAKOV for questions about this policy or to request access, correction or deletion of information. Updates to this policy will appear on this page with a new effective date.",
  },
  ru: {
    title: "Политика конфиденциальности",
    home: "Открыть Atlas",
    language: "Язык политики",
    effective: "Дата вступления в силу",
    draftTitle: "Черновик для проверки — политика ещё не опубликована",
    draftBody: "Оператор пока не утвердил эту политику для публикации. Текст ниже описывает подготовленную версию. Параметры размещения и хранения данных ещё требуют подтверждения. Этот черновик нельзя использовать как опубликованную политику приложения.",
    awaiting: "Ожидает подтверждения",
    pending: {
      approval: "Утверждение оператором",
      "effective-date": "Дата вступления в силу",
      "inactivity-period": "Срок неактивности поездки",
      hosting: "Хостинг и страна сервера",
      "retention-and-deletion": "Хранение и удаление серверных записей, включая события использования и данные защиты",
      backups: "Хранение и удаление резервных копий",
      "external-services": "Сервисы, включённые в развёрнутой версии",
    },
    operatorTitle: "Кто отвечает за Atlas",
    operatorBody: "Korsakov Atlas предоставляет IURII KORSAKOV, физическое лицо, под брендом Korsakov Group. Эта политика относится к сайту Atlas и его приложению для Android.",
    contact: "Вопросы о данных и запросы на удаление",
    dataTitle: "Какие данные обрабатывает Atlas и зачем",
    data: [
      { title: "Документы и планы поездки", body: "Вставленный текст, выбранные вами PDF, фото и снимки экрана с подтверждениями, текст, переданный через «Поделиться», и введённые планы отправляются на сервер Atlas для разбора поездки. Они могут содержать имена, номера бронирований, сведения о транспорте и отелях, места, даты, время и другие личные сведения из документа. Извлечённые факты нужны, чтобы показать маршрут и обнаружить пробелы в плане." },
      { title: "Доступ к поездке и настройки устройства", body: "Случайный ключ доступа связывает этот браузер с его поездкой. Atlas также использует выбранный язык и часовой пояс браузера. Для работы с этой версией не нужно создавать личную учётную запись." },
      { title: "Использование сервиса", body: "Atlas записывает просмотры общедоступных страниц о трансферах и нажатия на партнёрские ссылки, чтобы оценивать использование этих страниц и ссылок. Записи содержат маршрут, поставщика, расположение ссылки, разрешённые параметры кампании, идентификатор события и время. В этих записях нет текста билетов или ключа доступа к поездке." },
      { title: "Сеть и защита сервиса", body: "Сервисы, принимающие сетевой запрос, получают IP-адрес и технические сведения запроса. Atlas использует IP-адрес клиента в памяти сервера для ограничения злоупотреблений. Такие записи могут оставаться до перезапуска серверного процесса. Хостинг и сетевые провайдеры также могут обрабатывать сведения запросов, как описано ниже." },
    ],
    processingTitle: "Что происходит с импортированным документом",
    processing: [
      "Atlas извлекает текст выбранного PDF и разбирает переданный текст на своём сервере. Текст на фото, снимке экрана или скане PDF распознаёт программа, работающая на самом сервере Atlas; приложение для Android перед отправкой уменьшает фото и сохраняет его заново без геометок и других метаданных. Atlas не подключается к вашей электронной почте.",
      "Содержимое документов не передаётся внешней ИИ-модели, если вы сами не выбрали «Распознать с ИИ» для конкретного документа. Эта возможность появляется, только если оператор её включил и только после того, как Atlas не смог прочитать документ сам. Тогда текст документа один раз передаётся ИИ-модели, подключённой к серверу Atlas, и в поездку попадают только факты, буквально присутствующие в документе.",
      "В приложении для Android напоминания о поездке необязательны и рассчитываются на телефоне по сохранённым поездкам; служба push-уведомлений не используется. Кнопки, открывающие карту, маршрут, поиск статуса рейса, календарь или меню «Поделиться», передают выбранному вами приложению только адрес, номер рейса, время этой записи или краткий текст, которым вы делитесь; дальше действуют условия этого приложения. Если оператор подключил сервис данных о рейсах, кнопка «Проверить статус рейса» обращается к серверу Atlas, который передаёт сервису номер и дату этого рейса — без имени и номера брони — и показывает ответ, не сохраняя его. Фото билета, сделанное из Atlas, хранится во временном закрытом файле и удаляется после импорта.",
      "Веб-импорт не сохраняет весь переданный текст как исходный документ и не сохраняет загруженный PDF отдельным файлом. Сохраняются извлечённые факты бронирования, хэши источников и строки, подтверждающие эти факты. Поэтому сведения из документа остаются частью поездки до удаления по правилам ниже.",
    ],
    storageTitle: "Что хранится на устройстве",
    storage: [
      "Хранилище браузера содержит ключ доступа, выбранный язык и последний снимок поездки для чтения без сети. Снимок может содержать личные сведения поездки; исходный PDF или полный текст документа в него не добавляются. Atlas также хранит ограниченные сведения о кампании и состоянии учёта просмотров для собственных событий использования.",
      "Обладатель ключа доступа может открыть поездку. Защищайте устройство и ключ. Очистка данных браузера или удаление приложения могут убрать доступ и локальную копию; сами по себе они не отправляют запрос на удаление серверных записей. Копия без сети может устареть и оставаться на отключённом устройстве до очистки или до того, как приложение обнаружит истечение доступа.",
    ],
    hostingTitle: "Где обрабатываются серверные данные",
    host: "Хостинг-провайдер",
    country: "Страна или страны сервера",
    servicesTitle: "Внешние сервисы",
    servicesIntro: "Ниже перечислены используемые сервисы и цели обращения к ним. Сервис, принимающий запрос, также получает технические сведения, необходимые для соединения.",
    servicesUnverified: "OSRM присутствует в подготовленном коде. Полный список сервисов для публикации ещё нужно сверить с развёрнутой конфигурацией.",
    links: "Партнёрский сайт открывается, когда вы выбираете ссылку. В адресе могут быть фиксированные партнёрские параметры или идентификатор кампании. Atlas не добавляет к этим ссылкам ключ доступа к поездке, текст билета или даты бронирования. После перехода провайдер обрабатывает посещение и введённые вами сведения по своей политике. Atlas может получить комиссию за бронирование по партнёрской ссылке.",
    securityTitle: "Передача данных и защита доступа",
    security: [
      "Общедоступный сайт и приложение Atlas передают данные серверу Atlas по HTTPS. На сервере для доступа к поездке хранится хэш ключа. Локальный снимок и заметки, которые вы вводите на странице поездки, находятся в хранилище браузера и не являются хранилищем со сквозным шифрованием; заметки не отправляются на сервер и удаляются, когда вы удаляете поездку здесь.",
      "Эта версия загружает шрифты с самого сайта Atlas. Текущее представление карты не запрашивает внешние картографические тайлы или GPS устройства. Расчёт автомобильного маршрута по вашему запросу использует указанный выше сервис.",
    ],
    retentionTitle: "Хранение и истечение доступа",
    inactivity: "Доступ к поездке истекает после такого периода без обращений к серверу",
    expiry: "Обращение к поездке на сервере продлевает этот срок. После его истечения ключ перестаёт давать доступ; это не обещание физически стереть каждую копию в ту же секунду. Очистка истёкших поездок запускается при обращениях и очистке кэша. В этой версии нет отдельного периодического процесса, гарантирующего удаление всех неактивных поездок ровно в момент истечения. На записи событий использования срок неактивности поездки не распространяется.",
    backups: "Резервные копии",
    deletionTitle: "Как удалить поездку",
    deletion: [
      "Пока у вас есть доступ к поездке, откройте «Профиль → Удалить поездку» и подтвердите действие. После успешного ответа сервера Atlas очищает обычные записи поездки и производные данные, а также ключ доступа и снимок на этом устройстве. Если удалить не удалось, доступ сохраняется, чтобы вы могли подключиться и повторить запрос.",
      "Удаление поездки не отменяет брони у поставщиков услуг. Записи реальных операций или обязательств поставщиков могут храниться отдельно, как описано в разделе о сроках. Копии на других устройствах не стираются удалённо.",
      "Если доступ утрачен или вы хотите узнать об оставшихся сведениях, напишите оператору по адресу ниже. Опишите, что нужно удалить, и сообщите достаточно сведений для поиска поездки. Не отправляйте по почте сканы паспорта, реквизиты карты или ключ доступа: оператор согласует подходящий способ найти записи.",
    ],
    contactTitle: "Вопросы, исправления и запросы",
    contactBody: "Обратитесь к IURII KORSAKOV с вопросами об этой политике или запросом на доступ, исправление или удаление сведений. Обновления политики появятся на этой странице с новой датой вступления в силу.",
  },
};

export function inactivityDuration(seconds: number, language: Language): string {
  // Display the exact configured duration; do not turn a fixed number of days into calendar months.
  const units: Array<[number, string]> = [[86400, "day"], [3600, "hour"], [60, "minute"]];
  const [divisor, unit] = units.find(([value]) => seconds % value === 0) ?? [1, "second"];
  return new Intl.NumberFormat(language === "ru" ? "ru" : "en", { style: "unit", unit, unitDisplay: "long" }).format(seconds / divisor);
}
