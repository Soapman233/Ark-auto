using System.Text.Json.Nodes;
using System.Threading;

namespace ArkAuto;

internal sealed partial class Controller
{
    // A fresh manual-reset event stays signaled even if Stop wins the race
    // against worker startup. Never reset it, or share it between sessions.
    EventWaitHandle? stopChannel;

    void ArmStopChannel(JsonObject request)
    {
        CloseStopChannel();
        var nonce = Guid.NewGuid().ToString("N");
        var name = @"Local\ArkAuto.Stop." + request["session"]!.GetValue<string>() + "." + nonce;
        var handle = new EventWaitHandle(false, EventResetMode.ManualReset, name, out var created);
        if (!created)
        {
            handle.Dispose();
            throw new InvalidOperationException("本局停止信号已存在，未启动控制进程。");
        }
        stopChannel = handle;
        request["stopChannel"] = nonce;
    }

    bool SignalStopChannel()
    {
        try { return stopChannel?.Set() == true; }
        catch (Exception e) when (e is ObjectDisposedException or UnauthorizedAccessException
                                  or System.IO.IOException or System.ComponentModel.Win32Exception)
        {
            return false; // The STOP file remains an independent transport.
        }
    }

    void CloseStopChannel()
    {
        Interlocked.Exchange(ref stopChannel, null)?.Dispose();
    }
}
