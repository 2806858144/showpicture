param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("zh", "en")]
    [string]$Language
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

try {
    Add-Type -AssemblyName System.Speech
    Add-Type -ReferencedAssemblies ([System.Speech.Recognition.SpeechRecognitionEngine].Assembly.Location) -TypeDefinition @"
using System;
using System.Speech.Recognition;
using System.Threading.Tasks;

public static class ShowPictureDictation
{
    public static int Listen(string language)
    {
        RecognizerInfo selected = null;
        foreach (RecognizerInfo recognizer in SpeechRecognitionEngine.InstalledRecognizers())
        {
            if (recognizer.Culture.TwoLetterISOLanguageName == language)
            {
                selected = recognizer;
                break;
            }
        }
        if (selected == null)
        {
            Console.WriteLine("error\tlanguage");
            return 2;
        }

        using (var engine = new SpeechRecognitionEngine(selected))
        {
            engine.LoadGrammar(new DictationGrammar());
            engine.SetInputToDefaultAudioDevice();
            var completed = new TaskCompletionSource<RecognizeCompletedEventArgs>();
            engine.SpeechRecognized += (sender, args) =>
            {
                Console.WriteLine("text\t" + args.Result.Text.Replace('\r', ' ').Replace('\n', ' '));
            };
            engine.RecognizeCompleted += (sender, args) => completed.TrySetResult(args);
            engine.RecognizeAsync(RecognizeMode.Multiple);
            Console.WriteLine("ready");

            var stop = Task.Factory.StartNew(() => Console.ReadLine());
            if (Task.WaitAny(stop, completed.Task) == 0 && !completed.Task.IsCompleted)
            {
                engine.RecognizeAsyncStop();
            }
            if (!completed.Task.Wait(3000))
            {
                engine.RecognizeAsyncCancel();
                return 0;
            }
            if (completed.Task.Result.Error != null)
            {
                Console.WriteLine("error\taudio");
                return 3;
            }
            return 0;
        }
    }
}
"@
    exit ([ShowPictureDictation]::Listen($Language))
} catch {
    [Console]::WriteLine("error" + [char]9 + "audio")
    exit 3
}
