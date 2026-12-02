package ru.lavafrai.svogame.itemphysicguns.worker;

import com.google.gson.*;
import com.mojang.logging.LogUtils;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.*;
import net.minecraft.core.registries.Registries;
import net.minecraft.world.Difficulty;
import net.minecraft.world.item.*;
import net.minecraft.world.level.*;
import net.minecraft.world.level.levelgen.WorldOptions;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import net.minecraftforge.common.MinecraftForge;
import net.minecraftforge.event.TickEvent;
import net.minecraftforge.fml.common.Mod;
import net.minecraftforge.registries.ForgeRegistries;
import net.minecraft.nbt.Tag;
import ru.lavafrai.svogame.itemphysicguns.GroundProbe;
import ru.lavafrai.svogame.itemphysicguns.pose.PoseTable;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.TimeUnit;

@Mod("itemposeworker")
public final class RenderWorker {
    private final Map<String,ItemStack> stacks = new HashMap<>();
    private final Stage stage = new Stage();
    private JsonArray catalog;
    private boolean starting, serving;
    private String previousScreen = "";
    private volatile long lastRequest = System.nanoTime();
    private long lastPreview;

    public RenderWorker() {
        MinecraftForge.EVENT_BUS.addListener(this::tick);
        MinecraftForge.EVENT_BUS.addListener((net.minecraftforge.event.GameShuttingDownEvent event) -> stage.close());
    }

    private void tick(TickEvent.ClientTickEvent event) {
        if (event.phase != TickEvent.Phase.END) return;
        var mc = Minecraft.getInstance();
        if (serving) {
            if (System.nanoTime()-lastRequest > TimeUnit.MINUTES.toNanos(5)) mc.stop();
            if (lastPreview != 0 && System.nanoTime()-lastPreview > TimeUnit.SECONDS.toNanos(1)) {
                mc.getWindow().setFramerateLimit(30);
                lastPreview = 0;
            }
            return;
        }
        if (mc.getOverlay() != null) return;
        String screen = mc.screen == null ? "" : mc.screen.getClass().getName();
        if (!previousScreen.equals(screen)) {
            LogUtils.getLogger().info("Pose worker screen {}",screen);
            previousScreen = screen;
        }
        if (!starting && (mc.screen instanceof TitleScreen || mc.screen instanceof AccessibilityOnboardingScreen)) {
            starting = true;
            mc.options.pauseOnLostFocus = false;
            mc.options.framerateLimit().set(30);
            mc.options.enableVsync().set(false);
            mc.options.entityShadows().set(true);
            mc.options.renderDistance().set(3);
            mc.options.simulationDistance().set(5);
            // Separate saves avoid missing-registry dialogs after adding or removing mods.
            String mods = net.minecraftforge.fml.ModList.get().getMods().stream()
                .map(mod -> mod.getModId() + "=" + mod.getVersion()).sorted().collect(java.util.stream.Collectors.joining("\n"));
            String world = "ItemPoseStudio-" + UUID.nameUUIDFromBytes(mods.getBytes(StandardCharsets.UTF_8));
            if (mc.getLevelSource().levelExists(world)) mc.createWorldOpenFlows().loadLevel(mc.screen,world);
            else {
                var settings = new LevelSettings(world,GameType.CREATIVE,false,Difficulty.PEACEFUL,false,new GameRules(),WorldDataConfiguration.DEFAULT);
                mc.createWorldOpenFlows().createFreshLevel(world,settings,new WorldOptions(1,false,false),
                    access -> access.registryOrThrow(Registries.WORLD_PRESET).getHolderOrThrow(WorldPresets.FLAT).value().createWorldDimensions());
            }
        } else if (starting && mc.level != null && mc.player != null && mc.player.tickCount > 10) {
            serving = true;
            // Keep the hidden window from capturing the desktop pointer.
            mc.setScreen(new Screen(net.minecraft.network.chat.Component.literal("Pose worker")) {
                @Override public boolean isPauseScreen() { return false; }
            });
            var thread = new Thread(() -> serve(mc),"Item pose requests");
            thread.setDaemon(true);
            thread.start();
        }
    }

    private void index(Minecraft mc) {
        var seen = ItemStackLinkedSet.createTypeAndTagSet();
        CreativeModeTabs.tryRebuildTabContents(mc.level.enabledFeatures(),true,mc.level.registryAccess());
        for (var tab : CreativeModeTabs.allTabs()) {
            seen.addAll(tab.getDisplayItems());
            seen.addAll(tab.getSearchTabDisplayItems());
        }
        for (var item : ForgeRegistries.ITEMS) seen.add(item.getDefaultInstance());
        var entries = new TreeMap<String,JsonObject>();
        stacks.clear();
        for (var stack : seen) {
            if (stack.isEmpty()) continue;
            String id = ForgeRegistries.ITEMS.getKey(stack.getItem()).toString();
            String key = draftKey(stack, id);
            // Give different configured stacks separate preview handles even when they share a pose.
            String handle = key;
            if (stacks.containsKey(handle)) handle = id + stack.save(new net.minecraft.nbt.CompoundTag());
            stacks.put(handle,stack.copyWithCount(1));
            entries.put(handle,describe(stack,id,key,handle));
        }
        catalog = new JsonArray();
        entries.values().forEach(catalog::add);
    }

    private static String draftKey(ItemStack stack, String id) {
        var tag = stack.getTag();
        if (tag == null || tag.isEmpty()) return id;
        if (id.startsWith("tacz:")) {
            for (String field : List.of("GunId", "AttachmentId", "AmmoId")) {
                if (tag.contains(field, Tag.TAG_STRING)) return id + "/" + field + "=" + tag.getString(field);
            }
        }
        return id + tag;
    }

    private static JsonObject describe(ItemStack stack, String id, String key, String handle) {
        JsonObject entry = new JsonObject();
        entry.addProperty("handle",handle);
        entry.addProperty("key",key);
        entry.addProperty("id",id);
        entry.addProperty("name",stack.getHoverName().getString());
        return entry;
    }

    private JsonObject resolve(String input) throws IOException {
        var known = stacks.get(input);
        if (known != null) {
            String id = ForgeRegistries.ITEMS.getKey(known.getItem()).toString();
            return describe(known, id, draftKey(known, id), input);
        }
        int brace = input.indexOf('{');
        String id = brace < 0 ? input : input.substring(0,brace);
        var location = net.minecraft.resources.ResourceLocation.tryParse(id);
        if (location == null || !ForgeRegistries.ITEMS.containsKey(location)) throw new IOException("Unknown item: " + id);
        var stack = ForgeRegistries.ITEMS.getValue(location).getDefaultInstance();
        if (stack.isEmpty()) throw new IOException("Empty item: " + id);
        if (brace >= 0) try {
            stack.setTag(net.minecraft.nbt.TagParser.parseTag(input.substring(brace)));
        } catch (com.mojang.brigadier.exceptions.CommandSyntaxException e) { throw new IOException(e.getMessage(),e); }
        String key = draftKey(stack, location.toString());
        stacks.put(input,stack);
        return describe(stack,location.toString(),key,input);
    }

    private byte[] handle(Minecraft mc, JsonObject req) throws IOException {
        String op = req.get("op").getAsString();
        if (op.equals("stop")) { mc.stop(); return new byte[0]; }
        if (catalog == null || op.equals("refresh")) index(mc);
        if (op.equals("list") || op.equals("refresh")) return catalog.toString().getBytes(StandardCharsets.UTF_8);
        if (op.equals("resolve")) return resolve(req.get("handle").getAsString()).toString().getBytes(StandardCharsets.UTF_8);
        boolean preview = op.equals("preview");
        if (!op.equals("render") && !op.equals("auto") && !preview) throw new IOException("Unknown operation " + op);
        String handle = req.get("handle").getAsString();
        if (!stacks.containsKey(handle)) resolve(handle);
        if (op.equals("auto")) {
            var pose = stage.autoPlace(mc, stacks.get(handle), PoseTable.decode(req.getAsJsonObject("pose")));
            return new Gson().toJson(pose).getBytes(StandardCharsets.UTF_8);
        }
        if (preview) {
            if (lastPreview == 0) mc.getWindow().setFramerateLimit(120);
            lastPreview = System.nanoTime();
        }
        return stage.render(mc,stacks.get(handle),req,preview);
    }

    private byte[] requestOnRenderThread(Minecraft mc, JsonObject request) throws Exception {
        // A custom renderer may start loading its meshes on its first draw. Leave the render thread
        // free to upload them before measuring again.
        for (int attempt = 0; ; attempt++) {
            try {
                return mc.submit(() -> {
                    try { return handle(mc, request); }
                    catch (IOException e) { throw new UncheckedIOException(e); }
                }).get(60, TimeUnit.SECONDS);
            } catch (java.util.concurrent.ExecutionException ex) {
                if (!(ex.getCause() instanceof GroundProbe.NoSilhouette) || attempt >= 4) throw ex;
                Thread.sleep(100L << attempt);
            }
        }
    }

    private void serve(Minecraft mc) {
        Path address = Path.of(System.getProperty("itemstudio.address"));
        String token = UUID.randomUUID().toString();
        try (var server = new ServerSocket(0,8,InetAddress.getByName("127.0.0.1"))) {
            var endpoint = new JsonObject();
            endpoint.addProperty("port",server.getLocalPort());
            endpoint.addProperty("token",token);
            endpoint.addProperty("pid",ProcessHandle.current().pid());
            ProcessHandle.current().info().startInstant().ifPresent(time -> endpoint.addProperty("started", time.toEpochMilli()));
            endpoint.addProperty("signature",System.getProperty("itemstudio.signature"));
            Path tmp = Files.createTempFile(address.getParent(),"endpoint-",".tmp");
            Files.writeString(tmp,endpoint.toString());
            Files.move(tmp,address,StandardCopyOption.REPLACE_EXISTING,StandardCopyOption.ATOMIC_MOVE);
            LogUtils.getLogger().info("Item pose worker ready");
            while (mc.isRunning()) {
                try (var client = server.accept()) {
                    client.setSoTimeout(10000);
                    client.setTcpNoDelay(true);
                    var in = new DataInputStream(client.getInputStream());
                    var out = new DataOutputStream(new BufferedOutputStream(client.getOutputStream()));
                    if (!token.equals(in.readUTF())) continue;
                    int length = in.readInt();
                    if (length < 0 || length > 2_000_000) continue;
                    JsonObject req = JsonParser.parseString(new String(in.readNBytes(length),StandardCharsets.UTF_8)).getAsJsonObject();
                    lastRequest = System.nanoTime();
                    byte[] data;
                    boolean ok;
                    try {
                        data = requestOnRenderThread(mc, req);
                        ok = true;
                    } catch (Exception e) {
                        LogUtils.getLogger().warn("Pose request failed", e);
                        data = e.toString().getBytes(StandardCharsets.UTF_8);
                        ok = false;
                    }
                    out.writeBoolean(ok); out.writeInt(data.length); out.write(data); out.flush();
                } catch (IOException | RuntimeException e) { LogUtils.getLogger().warn("Pose connection closed",e); }
            }
        } catch (Exception e) { LogUtils.getLogger().error("Cannot serve pose requests",e); mc.execute(mc::stop); }
    }
}
