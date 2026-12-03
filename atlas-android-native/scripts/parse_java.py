#!/usr/bin/env python3
"""Check Java syntax with a JDK; not a replacement for the Android build."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="atlas-java-syntax-") as temp:
    subprocess.run([
        "java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-source", "17", "-target", "17",
        "-d", temp, str(root / "scripts/JavaSyntaxCheck.java")
    ], check=True)
    subprocess.run([
        "java", "-cp", temp, "JavaSyntaxCheck", str(root / "app/src")
    ], check=True)
