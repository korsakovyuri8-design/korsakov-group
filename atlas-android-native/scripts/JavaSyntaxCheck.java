import com.sun.source.util.JavacTask;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaCompiler;
import javax.tools.JavaFileObject;
import javax.tools.StandardJavaFileManager;
import javax.tools.ToolProvider;

/** Grammar-only check. This deliberately does not claim Android compilation. */
public final class JavaSyntaxCheck {
    public static void main(String[] args) throws IOException {
        if (args.length != 1) throw new IllegalArgumentException("Pass the Android module source directory");
        List<Path> sources = new ArrayList<>();
        try (var files = Files.walk(Path.of(args[0]))) {
            files.filter(Files::isRegularFile)
                    .filter(path -> path.toString().endsWith(".java"))
                    .sorted().forEach(sources::add);
        }
        if (sources.isEmpty()) throw new IllegalStateException("No Java sources");
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        if (compiler == null) throw new IllegalStateException("A JDK with jdk.compiler is required");
        DiagnosticCollector<JavaFileObject> diagnostics = new DiagnosticCollector<>();
        try (StandardJavaFileManager manager = compiler.getStandardFileManager(diagnostics, null, null)) {
            JavacTask task = (JavacTask) compiler.getTask(null, manager, diagnostics,
                    List.of("-source", "17", "-target", "17", "-proc:none"), null,
                    manager.getJavaFileObjectsFromPaths(sources));
            for (var ignored : task.parse()) { /* Parse every compilation unit. */ }
        }
        boolean failed = false;
        for (Diagnostic<? extends JavaFileObject> diagnostic : diagnostics.getDiagnostics()) {
            if (diagnostic.getKind() == Diagnostic.Kind.ERROR) {
                System.err.println(diagnostic);
                failed = true;
            }
        }
        if (failed) System.exit(1);
        System.out.println("Java 17 syntax parsed: " + sources.size()
                + " source files. Android type checking, resources and DEX compilation NOT performed.");
    }
}
