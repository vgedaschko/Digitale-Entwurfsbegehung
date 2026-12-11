using UnrealBuildTool;

public class EntwurfsbegehungTarget : TargetRules
{
	public EntwurfsbegehungTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.Add("Entwurfsbegehung");
	}
}
