package ru.lavafrai.svogame.itemphysicguns.editor;

import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import ru.lavafrai.svogame.itemphysicguns.pose.Pose;
import ru.lavafrai.svogame.itemphysicguns.pose.PoseTable;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.concurrent.*;

import static org.junit.Assert.*;

public class PoseFileTest {
    @Rule public TemporaryFolder directory = new TemporaryFolder();
    private static final String ITEM = "example:tool";
    private static final String VARIANT = ITEM + "{CustomModelData:7}";

    private Path file() { return directory.getRoot().toPath().resolve("poses.json"); }
    private static Pose moved(float x) { return new Pose(x, 0, 0, 0, 0, 0, 1); }

    @Test public void savingInheritedValueRemovesOnlyTheVariantOverride() throws Exception {
        PoseFile.update(file(), ITEM, ITEM, table -> moved(1));
        PoseFile.update(file(), VARIANT, ITEM, table -> Pose.IDENTITY);
        assertEquals(Pose.IDENTITY, PoseTable.effective(PoseFile.read(file()), VARIANT, ITEM));
        PoseFile.update(file(), VARIANT, ITEM, table -> table.get(ITEM));
        var saved = PoseFile.read(file());
        assertFalse(saved.containsKey(VARIANT));
        assertEquals(moved(1), PoseTable.effective(saved, VARIANT, ITEM));
    }

    @Test public void concurrentEditsReadTheLastCommittedPose() throws Exception {
        var start = new CountDownLatch(1);
        var pool = Executors.newFixedThreadPool(4);
        try {
            var edits = new ArrayList<Future<Pose>>();
            for (int i = 0; i < 16; i++) {
                edits.add(pool.submit(() -> {
                    start.await();
                    return PoseFile.update(file(), ITEM, ITEM,
                        table -> moved(PoseTable.effective(table, ITEM, ITEM).x() + 1));
                }));
            }
            start.countDown();
            for (var edit : edits) edit.get(10, TimeUnit.SECONDS);
            assertEquals(moved(16), PoseFile.read(file()).get(ITEM));
        } finally {
            pool.shutdownNow();
        }
    }

    @Test public void rejectedEditLeavesFileIntact() throws Exception {
        PoseFile.update(file(), ITEM, ITEM, table -> moved(2));
        byte[] before = Files.readAllBytes(file());
        assertThrows(IllegalArgumentException.class,
            () -> PoseFile.update(file(), ITEM, ITEM, table -> moved(Float.NaN)));
        assertArrayEquals(before, Files.readAllBytes(file()));
    }
}
