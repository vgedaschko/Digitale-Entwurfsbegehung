using UnrealBuildTool;

public class EntwurfsbegehungEditorTarget : TargetRules
{
	public EntwurfsbegehungEditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.Add("Entwurfsbegehung");
	}
}
