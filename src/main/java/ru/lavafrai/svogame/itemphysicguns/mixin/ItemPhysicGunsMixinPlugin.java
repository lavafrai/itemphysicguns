package ru.lavafrai.svogame.itemphysicguns.mixin;

import org.objectweb.asm.tree.ClassNode;
import org.spongepowered.asm.mixin.extensibility.IMixinConfigPlugin;
import org.spongepowered.asm.mixin.extensibility.IMixinInfo;
import ru.lavafrai.svogame.itemphysicguns.platform.ModDiscovery;

import java.util.List;
import java.util.Set;

public class ItemPhysicGunsMixinPlugin implements IMixinConfigPlugin {
    @Override
    public boolean shouldApplyMixin(String target, String mixin) {
        return switch (target) {
            case "team.creative.itemphysic.client.ItemPhysicClient" -> ModDiscovery.isLoaded("itemphysic");
            case "team.creative.itemphysiclite.ItemPhysicLite" -> ModDiscovery.isLoaded("itemphysiclite");
            default -> true;
        };
    }

    @Override public void onLoad(String mixinPackage) {}
    @Override public String getRefMapperConfig() { return null; }
    @Override public List<String> getMixins() { return null; }
    @Override public void acceptTargets(Set<String> mine, Set<String> others) {}
    @Override public void preApply(String target, ClassNode node, String mixin, IMixinInfo info) {}
    @Override public void postApply(String target, ClassNode node, String mixin, IMixinInfo info) {}
}
