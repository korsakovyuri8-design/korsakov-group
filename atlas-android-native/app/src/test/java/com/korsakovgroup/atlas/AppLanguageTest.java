package com.korsakovgroup.atlas;

import org.junit.Test;
import java.util.Locale;
import static org.junit.Assert.assertEquals;

public class AppLanguageTest {
    @Test public void russianDeviceDefaultsToRussian() {
        assertEquals("ru", AppLanguage.resolve(null, Locale.forLanguageTag("ru-RU")));
    }
    @Test public void englishDeviceDefaultsToEnglish() {
        assertEquals("en", AppLanguage.resolve(null, Locale.forLanguageTag("en-US")));
    }
    @Test public void otherLanguageFallsBackToEnglish() {
        assertEquals("en", AppLanguage.resolve(null, Locale.forLanguageTag("uz-UZ")));
    }
    @Test public void englishChoiceOverridesRussianDevice() {
        assertEquals("en", AppLanguage.resolve("en", Locale.forLanguageTag("ru-RU")));
    }
    @Test public void russianChoiceOverridesEnglishDevice() {
        assertEquals("ru", AppLanguage.resolve("ru", Locale.forLanguageTag("en-US")));
    }
    @Test public void invalidSavedChoiceUsesDevice() {
        assertEquals("ru", AppLanguage.resolve("zz", Locale.forLanguageTag("ru-RU")));
    }
}
