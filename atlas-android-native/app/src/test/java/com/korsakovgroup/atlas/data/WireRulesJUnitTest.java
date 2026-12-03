package com.korsakovgroup.atlas.data;

import org.junit.Test;

/** Run the same boundary cases from the normal Gradle unit-test task. */
public final class WireRulesJUnitTest {
    @Test public void protocolBoundariesAndAtomicImportOutcomes() {
        WireRulesTest.main(new String[0]);
    }
}
