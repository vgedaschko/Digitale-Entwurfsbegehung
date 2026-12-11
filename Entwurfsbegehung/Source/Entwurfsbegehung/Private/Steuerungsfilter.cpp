// Steuerungsfilter fuer die Entwurfsbegehung.
//
// Pixel Streaming 2 nimmt im Modus "Any" Eingaben von allen verbundenen Browsern an.
// Dieser Filter laesst Eingaben nur von genau einem Browser durch: dem, der zuletzt eine
// gueltige Steuerungsmarke vorgelegt hat. Die Marke stellt der Begehungsserver aus
// (HMAC-SHA1 ueber Epoche und Sitzungskennung mit einem gemeinsamen Schluessel, der beim
// Start per Kommandozeile -BegehungSchluessel=<hex> uebergeben wird).
//
// Loslass-Ereignisse (Taste los, Maustaste los, Touch-Ende ...) werden von allen Browsern
// angenommen, damit beim Wechsel keine Taste haengen bleibt. Zusaetzlich loest der Filter
// beim Wechsel alle Tasten und Maustasten, die der bisherige Steuernde noch haelt.

#include "Containers/Ticker.h"
#include "Dom/JsonObject.h"
#include "IPixelStreaming2InputHandler.h"
#include "IPixelStreaming2Module.h"
#include "IPixelStreaming2Streamer.h"
#include "Misc/CommandLine.h"
#include "Misc/Parse.h"
#include "Misc/SecureHash.h"
#include "Modules/ModuleManager.h"
#include "PixelStreaming2InputEnums.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"
#include "Serialization/MemoryReader.h"
#include "Serialization/MemoryWriter.h"

DEFINE_LOG_CATEGORY_STATIC(LogBegehungSteuerung, Log, All);

namespace Begehung
{
	using FHandler = IPixelStreaming2InputHandler::MessageHandlerFn;

	// Nachrichten, die nur der steuernde Browser senden darf.
	static const TCHAR* GesperrteNachrichten[] = {
		TEXT("TextboxEntry"), TEXT("Command"),
		TEXT("KeyDown"), TEXT("KeyPress"),
		TEXT("MouseEnter"), TEXT("MouseDown"), TEXT("MouseMove"), TEXT("MouseWheel"), TEXT("MouseDouble"),
		TEXT("TouchStart"), TEXT("TouchMove"),
		TEXT("GamepadButtonPressed"), TEXT("GamepadAnalog"), TEXT("GamepadConnected"),
		TEXT("XREyeViews"), TEXT("XRHMDTransform"), TEXT("XRControllerTransform"),
		TEXT("XRButtonPressed"), TEXT("XRButtonTouched"), TEXT("XRAnalog"), TEXT("XRSystem")
	};

	static FString ToHex(const uint8* Data, int32 Num)
	{
		return BytesToHex(Data, Num).ToLower();
	}

	class FSteuerungsfilter
	{
	public:
		void Start()
		{
			FString SchluesselHex;
			if (FParse::Value(FCommandLine::Get(), TEXT("BegehungSchluessel="), SchluesselHex) && SchluesselHex.Len() >= 32)
			{
				Schluessel.SetNumUninitialized(SchluesselHex.Len() / 2);
				HexToBytes(SchluesselHex, Schluessel.GetData());
				UE_LOG(LogBegehungSteuerung, Log, TEXT("Steuerungsfilter aktiv: Eingaben nur vom Browser mit gueltiger Steuerungsmarke."));
			}
			else
			{
				UE_LOG(LogBegehungSteuerung, Log, TEXT("Kein -BegehungSchluessel angegeben: Steuerungsfilter inaktiv, alle Browser duerfen steuern."));
				return;
			}
			TickHandle = FTSTicker::GetCoreTicker().AddTicker(
				FTickerDelegate::CreateRaw(this, &FSteuerungsfilter::Pruefen), 0.25f);
		}

		void Stop()
		{
			if (TickHandle.IsValid())
			{
				FTSTicker::RemoveTicker(TickHandle);
				TickHandle.Reset();
			}
		}

	private:
		TArray<uint8> Schluessel;
		FTSTicker::FDelegateHandle TickHandle;
		TWeakPtr<IPixelStreaming2InputHandler> VerdrahteterHandler;
		TWeakPtr<IPixelStreaming2Streamer> Streamer;

		FString Steuernder;           // Pixel-Streaming-PlayerId des steuernden Browsers
		double Epoche = 0.0;          // zuletzt angenommene Epoche, waechst nur
		FString Sitzung;              // Sitzungskennung des Begehungsservers zur Epoche
		TMap<FString, TSet<uint8>> GehalteneTasten;
		TMap<FString, TSet<uint8>> GehalteneMaustasten;

		FHandler OriginalKeyUp;
		FHandler OriginalMouseUp;

		bool Pruefen(float)
		{
			if (!FModuleManager::Get().IsModuleLoaded(TEXT("PixelStreaming2")))
			{
				return true;
			}
			IPixelStreaming2Module& Modul = IPixelStreaming2Module::Get();
			if (!Modul.IsReady())
			{
				return true;
			}
			Modul.ForEachStreamer([this](TSharedPtr<IPixelStreaming2Streamer> Kandidat) {
				if (!Kandidat)
				{
					return;
				}
				TSharedPtr<IPixelStreaming2InputHandler> Handler = Kandidat->GetInputHandler().Pin();
				if (Handler && Handler != VerdrahteterHandler.Pin())
				{
					Verdrahten(Kandidat, Handler);
				}
			});
			return true;
		}

		bool DarfSteuern(const FString& PlayerId) const
		{
			return !Steuernder.IsEmpty() && PlayerId == Steuernder;
		}

		void Verdrahten(TSharedPtr<IPixelStreaming2Streamer> InStreamer, TSharedPtr<IPixelStreaming2InputHandler> Handler)
		{
			Streamer = InStreamer;
			VerdrahteterHandler = Handler;
			Steuernder.Reset();

			for (const TCHAR* Name : GesperrteNachrichten)
			{
				if (!Handler->GetToStreamerProtocol()->Find(Name))
				{
					continue;
				}
				FHandler Original = Handler->FindMessageHandler(Name);
				if (!Original)
				{
					continue;
				}
				const FString Typ(Name);
				Handler->RegisterMessageHandler(Name, [this, Original, Typ](FString SourceId, FMemoryReader Ar) {
					if (!DarfSteuern(SourceId))
					{
						return;
					}
					if (Typ == TEXT("KeyDown") || Typ == TEXT("MouseDown"))
					{
						TArray<uint8> Daten = Lesen(Ar);
						if (Daten.Num() > 0)
						{
							(Typ == TEXT("KeyDown") ? GehalteneTasten : GehalteneMaustasten).FindOrAdd(SourceId).Add(Daten[0]);
						}
						Original(SourceId, FMemoryReader(Daten));
						return;
					}
					Original(SourceId, Ar);
				});
			}

			// Loslassen merken, aber immer durchlassen.
			OriginalKeyUp = Handler->FindMessageHandler(TEXT("KeyUp"));
			if (OriginalKeyUp)
			{
				Handler->RegisterMessageHandler(TEXT("KeyUp"), [this](FString SourceId, FMemoryReader Ar) {
					TArray<uint8> Daten = Lesen(Ar);
					if (Daten.Num() > 0)
					{
						if (TSet<uint8>* Satz = GehalteneTasten.Find(SourceId))
						{
							Satz->Remove(Daten[0]);
						}
					}
					OriginalKeyUp(SourceId, FMemoryReader(Daten));
				});
			}
			OriginalMouseUp = Handler->FindMessageHandler(TEXT("MouseUp"));
			if (OriginalMouseUp)
			{
				Handler->RegisterMessageHandler(TEXT("MouseUp"), [this](FString SourceId, FMemoryReader Ar) {
					TArray<uint8> Daten = Lesen(Ar);
					if (Daten.Num() > 0)
					{
						if (TSet<uint8>* Satz = GehalteneMaustasten.Find(SourceId))
						{
							Satz->Remove(Daten[0]);
						}
					}
					OriginalMouseUp(SourceId, FMemoryReader(Daten));
				});
			}

			// UIInteraction: Steuerungsmarken selbst auswerten, alles andere nur vom Steuernden.
			FHandler OriginalUi = Handler->FindMessageHandler(TEXT("UIInteraction"));
			Handler->RegisterMessageHandler(TEXT("UIInteraction"), [this, OriginalUi](FString SourceId, FMemoryReader Ar) {
				TArray<uint8> Daten = Lesen(Ar);
				FString Deskriptor;
				if (DeskriptorLesen(Daten, Deskriptor) && MarkeVerarbeiten(SourceId, Deskriptor))
				{
					return;
				}
				if (DarfSteuern(SourceId) && OriginalUi)
				{
					OriginalUi(SourceId, FMemoryReader(Daten));
				}
			});

			// Befehle wie Bitrate oder Konsolenbefehle nur fuer den Steuernden.
			Handler->SetElevatedCheck([this](FString PlayerId) { return DarfSteuern(PlayerId); });

			UE_LOG(LogBegehungSteuerung, Log, TEXT("Steuerungsfilter mit Streamer '%s' verbunden."), *InStreamer->GetId());
		}

		static TArray<uint8> Lesen(FMemoryReader& Ar)
		{
			TArray<uint8> Daten;
			const int64 Rest = Ar.TotalSize() - Ar.Tell();
			if (Rest > 0)
			{
				Daten.SetNumUninitialized(static_cast<int32>(Rest));
				Ar.Serialize(Daten.GetData(), Rest);
			}
			return Daten;
		}

		static bool DeskriptorLesen(const TArray<uint8>& Daten, FString& Out)
		{
			if (Daten.Num() < 2)
			{
				return false;
			}
			const uint16 Laenge = static_cast<uint16>(Daten[0] | (Daten[1] << 8));
			if (Daten.Num() < 2 + Laenge * 2)
			{
				return false;
			}
			Out.Reset(Laenge);
			for (int32 i = 0; i < Laenge; ++i)
			{
				const int32 Pos = 2 + i * 2;
				Out.AppendChar(static_cast<TCHAR>(Daten[Pos] | (Daten[Pos + 1] << 8)));
			}
			return true;
		}

		bool MarkeVerarbeiten(const FString& SourceId, const FString& Deskriptor)
		{
			TSharedPtr<FJsonObject> Json;
			TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Deskriptor);
			if (!FJsonSerializer::Deserialize(Reader, Json) || !Json.IsValid())
			{
				return false;
			}
			FString Typ;
			if (!Json->TryGetStringField(TEXT("typ"), Typ) || Typ != TEXT("steuerungsmarke"))
			{
				return false;
			}
			double NeueEpoche = 0.0;
			FString NeueSitzung, Mac;
			if (!Json->TryGetNumberField(TEXT("epoche"), NeueEpoche)
				|| !Json->TryGetStringField(TEXT("sitzung"), NeueSitzung)
				|| !Json->TryGetStringField(TEXT("mac"), Mac))
			{
				Antworten(SourceId, TEXT("abgelehnt"), TEXT("unvollstaendig"));
				return true;
			}

			const FString Klartext = FString::Printf(TEXT("steuerung:%.0f:%s"), NeueEpoche, *NeueSitzung);
			const FTCHARToUTF8 Utf8(*Klartext);
			uint8 Hash[FSHA1::DigestSize];
			FSHA1::HMACBuffer(Schluessel.GetData(), Schluessel.Num(), Utf8.Get(), Utf8.Length(), Hash);
			const FString Erwartet = ToHex(Hash, FSHA1::DigestSize);

			if (!Erwartet.Equals(Mac.ToLower(), ESearchCase::CaseSensitive))
			{
				UE_LOG(LogBegehungSteuerung, Warning, TEXT("Ungueltige Steuerungsmarke von %s verworfen."), *SourceId);
				Antworten(SourceId, TEXT("abgelehnt"), TEXT("signatur"));
				return true;
			}
			if (NeueEpoche < Epoche || (NeueEpoche == Epoche && SourceId != Steuernder))
			{
				Antworten(SourceId, TEXT("abgelehnt"), TEXT("veraltet"));
				return true;
			}

			if (SourceId != Steuernder)
			{
				Loslassen(Steuernder);
				UE_LOG(LogBegehungSteuerung, Log, TEXT("Steuerung wechselt von %s zu %s (Epoche %.0f)."),
					Steuernder.IsEmpty() ? TEXT("niemand") : *Steuernder, *SourceId, NeueEpoche);
			}
			Steuernder = SourceId;
			Epoche = NeueEpoche;
			Sitzung = NeueSitzung;
			Antworten(SourceId, TEXT("angenommen"), FString());
			return true;
		}

		void Loslassen(const FString& PlayerId)
		{
			if (PlayerId.IsEmpty())
			{
				return;
			}
			if (TSet<uint8>* Tasten = GehalteneTasten.Find(PlayerId))
			{
				for (uint8 Taste : *Tasten)
				{
					if (OriginalKeyUp)
					{
						TArray<uint8> Daten = { Taste };
						OriginalKeyUp(PlayerId, FMemoryReader(Daten));
					}
				}
				Tasten->Reset();
			}
			if (TSet<uint8>* Knoepfe = GehalteneMaustasten.Find(PlayerId))
			{
				for (uint8 Knopf : *Knoepfe)
				{
					if (OriginalMouseUp)
					{
						// Button, X, Y (uint16, Mitte des Bildes)
						TArray<uint8> Daten = { Knopf, 0x00, 0x80, 0x00, 0x80 };
						OriginalMouseUp(PlayerId, FMemoryReader(Daten));
					}
				}
				Knoepfe->Reset();
			}
		}

		void Antworten(const FString& PlayerId, const TCHAR* Ergebnis, const FString& Grund)
		{
			TSharedPtr<IPixelStreaming2Streamer> S = Streamer.Pin();
			if (!S)
			{
				return;
			}
			TSharedRef<FJsonObject> Json = MakeShared<FJsonObject>();
			Json->SetStringField(TEXT("typ"), TEXT("steuerungsantwort"));
			Json->SetStringField(TEXT("ergebnis"), Ergebnis);
			Json->SetNumberField(TEXT("epoche"), Epoche);
			if (!Grund.IsEmpty())
			{
				Json->SetStringField(TEXT("grund"), Grund);
			}
			FString Text;
			TSharedRef<TJsonWriter<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>> Writer =
				TJsonWriterFactory<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>::Create(&Text);
			FJsonSerializer::Serialize(Json, Writer);
			S->SendPlayerMessage(PlayerId, TEXT("Response"), Text);
		}
	};
}

class FEntwurfsbegehungModule : public IModuleInterface
{
public:
	virtual void StartupModule() override
	{
		if (IsRunningCommandlet())
		{
			return;
		}
		Filter.Start();
	}

	virtual void ShutdownModule() override
	{
		Filter.Stop();
	}

private:
	Begehung::FSteuerungsfilter Filter;
};

IMPLEMENT_PRIMARY_GAME_MODULE(FEntwurfsbegehungModule, Entwurfsbegehung, "Entwurfsbegehung");
