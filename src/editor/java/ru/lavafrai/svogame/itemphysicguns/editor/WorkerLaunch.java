package ru.lavafrai.svogame.itemphysicguns.editor;

import com.google.gson.Gson;
import java.lang.management.ManagementFactory;
import java.nio.file.*;
import java.util.*;

/** Runs in ForgeGradle's configured JavaExec to export its resolved launcher without starting the game. */
public final class WorkerLaunch {
    record Spec(String java, String directory, String modDirectory, String modClasses, List<String> arguments, String buildId) {}
    public static void main(String[] args) throws Exception {
        Path out = Path.of(System.getProperty("itemstudio.spec"));
        var arguments = new ArrayList<String>();
        for (String arg : ManagementFactory.getRuntimeMXBean().getInputArguments()) {
            if (!arg.startsWith("-Ditemstudio.") && !arg.startsWith("-agentlib:")) arguments.add(arg);
        }
        arguments.add("-cp");
        arguments.add(System.getProperty("java.class.path"));
        arguments.add("cpw.mods.bootstraplauncher.BootstrapLauncher");
        arguments.addAll(List.of(args));
        String mods = Objects.requireNonNull(System.getenv("MOD_CLASSES"),"Missing Forge mod paths");
        var digest = java.security.MessageDigest.getInstance("SHA-256");
        for (String root : mods.split(java.io.File.pathSeparator)) {
            Path dir = Path.of(root.substring(root.indexOf("%%")+2));
            if (Files.isDirectory(dir)) try (var tree = Files.walk(dir)) {
                for (Path file : tree.filter(Files::isRegularFile).sorted().toList()) digest.update(Files.readAllBytes(file));
            }
        }
        var spec = new Spec(ProcessHandle.current().info().command().orElseThrow(), Path.of("").toAbsolutePath().toString(),
            System.getProperty("itemstudio.modDir"), mods, arguments, HexFormat.of().formatHex(digest.digest()));
        Files.createDirectories(out.getParent());
        Path tmp = Files.createTempFile(out.getParent(), "worker-", ".json");
        try {
            Files.writeString(tmp, new Gson().toJson(spec));
            try {
                Files.move(tmp, out, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(tmp, out, StandardCopyOption.REPLACE_EXISTING);
            }
        } finally {
            Files.deleteIfExists(tmp);
        }
    }
}
