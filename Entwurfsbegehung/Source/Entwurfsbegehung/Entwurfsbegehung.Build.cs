using UnrealBuildTool;

public class Entwurfsbegehung : ModuleRules
{
	public Entwurfsbegehung(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine" });
		PrivateDependencyModuleNames.AddRange(new[]
		{
			"Json",
			"PixelStreaming2",
			"PixelStreaming2Core",
			"PixelStreaming2Input"
		});
	}
}
