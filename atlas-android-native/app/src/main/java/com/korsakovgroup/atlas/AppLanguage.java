package com.korsakovgroup.atlas;

import java.util.Locale;

/** Device language on initial setup; user-selected language has precedence. */
public final class AppLanguage {
    private AppLanguage() {}

    public static String fromDevice(Locale locale) {
        return locale != null && "ru".equalsIgnoreCase(locale.getLanguage()) ? "ru" : "en";
    }

    public static String resolve(String savedChoice, Locale deviceLocale) {
        if ("ru".equals(savedChoice) || "en".equals(savedChoice)) return savedChoice;
        return fromDevice(deviceLocale);
    }
}
