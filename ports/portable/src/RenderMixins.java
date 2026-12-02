package ru.lavafrai.svogame.itemphysicguns.portable;

import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;
import org.objectweb.asm.tree.ClassNode;
import org.objectweb.asm.tree.InsnList;
import org.objectweb.asm.tree.MethodInsnNode;
import org.objectweb.asm.tree.MethodNode;
import org.objectweb.asm.tree.VarInsnNode;
import org.spongepowered.asm.mixin.extensibility.IMixinConfigPlugin;
import org.spongepowered.asm.mixin.extensibility.IMixinInfo;

import java.util.List;
import java.util.Set;

public final class RenderMixins implements IMixinConfigPlugin {
    private static final String HOOK = "ru/lavafrai/svogame/itemphysicguns/portable/Hooks";
    private static final String FULL = "team/creative/itemphysic/client/ItemPhysicClient.class";
    private static final String LITE = "team/creative/itemphysiclite/ItemPhysicLite.class";

    @Override public void onLoad(String mixinPackage) {}
    @Override public String getRefMapperConfig() { return null; }
    @Override public List<String> getMixins() { return null; }
    @Override public void acceptTargets(Set<String> own, Set<String> other) {}
    @Override public void preApply(String target, ClassNode node, String mixin, IMixinInfo info) {}

    @Override
    public boolean shouldApplyMixin(String target, String mixin) {
        if (mixin.endsWith(".ClientTick")) return Smoke.RUN_ID != null;
        if (mixin.endsWith(".VanillaDrop")) {
            var loader = RenderMixins.class.getClassLoader();
            return loader.getResource(FULL) == null && loader.getResource(LITE) == null;
        }
        return true;
    }

    @Override
    public void postApply(String target, ClassNode node, String mixin, IMixinInfo info) {
        if (mixin.endsWith(".ClientTick")) {
            var method = method(node, "tick");
            for (var instruction : method.instructions.toArray()) {
                if (instruction.getOpcode() == Opcodes.RETURN) {
                    method.instructions.insertBefore(instruction, invoke("tick", 0));
                }
            }
            method.maxStack = Math.max(method.maxStack, 1);
        } else if (mixin.endsWith(".ExtractDrop")) {
            var method = method(node, "extract");
            method.instructions.insert(invoke("extract", 1, 2));
            method.maxStack = Math.max(method.maxStack, 2);
        } else if (mixin.endsWith(".VanillaDrop")) {
            installVanillaHook(node);
        } else {
            installRenderHook(node);
        }
    }

    private static void installVanillaHook(ClassNode node) {
        var method = method(node, "dropRender");
        String pose = GameAccess.binding("Pose").replace('.', '/');
        int poseSlot = poseSlot(method, pose);
        if (poseSlot < 2) throw new IllegalStateException("Missing PoseStack in the item renderer");
        for (var instruction : method.instructions.toArray()) {
            if (instruction instanceof MethodInsnNode call && call.owner.equals(pose)
                    && (call.desc.startsWith("(Lorg/joml/Quaternion") || call.name.equals("rotate"))) {
                method.instructions.insert(instruction, invoke("applyVanilla", 1, poseSlot));
                method.maxStack += 2;
                return;
            }
        }
        throw new IllegalStateException("No vanilla item rotation point in " + node.name);
    }

    private static void installRenderHook(ClassNode node) {
        String pose = GameAccess.binding("Pose").replace('.', '/');
        for (var method : node.methods) {
            if ((method.access & Opcodes.ACC_STATIC) == 0 || !Set.of("render", "submit").contains(method.name)) continue;
            int poseSlot = poseSlot(method, pose);
            if (poseSlot < 1) continue;
            int rotations = 0;
            for (var instruction : method.instructions.toArray()) {
                if (instruction instanceof MethodInsnNode call && call.owner.equals(pose)
                        && call.desc.startsWith("(Lorg/joml/Quaternion") && ++rotations == 2) {
                    method.instructions.insert(instruction, invoke("apply", 0, poseSlot));
                    method.maxStack = Math.max(method.maxStack, 2);
                    return;
                }
            }
        }
        throw new IllegalStateException("No supported ItemPhysic rotation point in " + node.name);
    }

    private static int poseSlot(MethodNode method, String pose) {
        int slot = (method.access & Opcodes.ACC_STATIC) == 0 ? 1 : 0;
        for (var type : Type.getArgumentTypes(method.desc)) {
            if (type.getSort() == Type.OBJECT && type.getInternalName().equals(pose)) return slot;
            slot += type.getSize();
        }
        return -1;
    }

    private static MethodNode method(ClassNode node, String key) {
        String[] binding = GameAccess.member(key);
        return node.methods.stream().filter(m -> m.name.equals(binding[1]) && m.desc.equals(binding[2]))
                .findFirst().orElseThrow(() -> new IllegalStateException("Missing " + key + " in " + node.name));
    }

    private static InsnList invoke(String method, int... localSlots) {
        var instructions = new InsnList();
        for (int local : localSlots) instructions.add(new VarInsnNode(Opcodes.ALOAD, local));
        String descriptor = "(" + "Ljava/lang/Object;".repeat(localSlots.length) + ")V";
        instructions.add(new MethodInsnNode(Opcodes.INVOKESTATIC, HOOK, method, descriptor, false));
        return instructions;
    }
}
