#!/usr/bin/env python3
"""Execute production protocol rules on the available JVM, without claiming an Android build."""
from pathlib import Path
import subprocess
import tempfile
root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="atlas-wire-rules-") as out:
    subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-source", "17", "-target", "17", "-d", out,
        str(root / "app/src/main/java/com/korsakovgroup/atlas/data/WireRules.java"),
        str(root / "app/src/test/java/com/korsakovgroup/atlas/data/WireRulesTest.java")], check=True)
    subprocess.run(["java", "-cp", out, "com.korsakovgroup.atlas.data.WireRulesTest"], check=True)
