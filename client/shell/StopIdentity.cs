using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using Microsoft.Win32.SafeHandles;

namespace ArkAuto;

internal static class StopIdentity
{
    const uint GenericRead = 0x80000000, ShareRead = 1, OpenExisting = 3;
    const uint OpenReparsePoint = 0x00200000, BackupSemantics = 0x02000000;
    const int FileIdInfo = 18;

    [StructLayout(LayoutKind.Sequential)]
    struct FileInformation
    {
        // FILETIME consists of two DWORDs with 4-byte alignment.
        internal uint Attributes, CreatedLow, CreatedHigh, AccessLow, AccessHigh, WrittenLow, WrittenHigh;
        internal uint Volume, SizeHigh, SizeLow, Links, IndexHigh, IndexLow;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct Identity
    {
        internal ulong Volume, IdLow, IdHigh;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
    static extern SafeFileHandle CreateFileW(string path, uint access, uint share, IntPtr security,
        uint creation, uint flags, IntPtr template);

    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle file, out FileInformation info);

    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandleEx(SafeFileHandle file, int kind, out Identity info, uint size);

    static IOException Unverified(int error) =>
        new("无法核验停止标记，已保留停止状态。", new Win32Exception(error));

    static bool HasParent(DirectoryInfo directory)
    {
        if (directory.Parent is { } parent && !HasParent(parent)) return false;
        FileAttributes attributes;
        try { attributes = File.GetAttributes(directory.FullName); }
        catch (FileNotFoundException) when (directory.Parent != null) { return false; }
        catch (DirectoryNotFoundException) when (directory.Parent != null) { return false; }
        if ((attributes & (FileAttributes.Directory | FileAttributes.ReparsePoint)) != FileAttributes.Directory)
            throw new IOException("停止标记的上级路径不是普通目录。");
        return true;
    }

    internal static string? Read(string path)
    {
        var full = Path.GetFullPath(path);
        if (Path.GetDirectoryName(full) is not { } folder ||
            full.AsSpan(Path.GetPathRoot(full)!.Length).Contains(':'))
            throw new IOException("停止标记路径无效。");
        if (!HasParent(new DirectoryInfo(folder))) return null;

        // Deny concurrent writers and deletion while reading all evidence from this one handle.
        using var handle = CreateFileW(full, GenericRead, ShareRead, IntPtr.Zero, OpenExisting,
                                       OpenReparsePoint | BackupSemantics, IntPtr.Zero);
        if (handle.IsInvalid)
        {
            int error = Marshal.GetLastWin32Error();
            if (error == 2) return null; // ERROR_FILE_NOT_FOUND
            throw Unverified(error);
        }
        if (!GetFileInformationByHandle(handle, out var file))
            throw Unverified(Marshal.GetLastWin32Error());
        if (((FileAttributes)file.Attributes & (FileAttributes.Directory | FileAttributes.ReparsePoint)) != 0 ||
            file.Links != 1)
            throw new IOException("停止标记不是独立的普通文件。");
        if (file.SizeHigh != 0 || file.SizeLow > 64 * 1024)
            throw new IOException("停止标记超过 64 KiB，已保留停止状态。");
        if (!GetFileInformationByHandleEx(handle, FileIdInfo, out var id, (uint)Marshal.SizeOf<Identity>()))
            throw Unverified(Marshal.GetLastWin32Error());
        if ((id.IdHigh | id.IdLow) == 0)
            throw new IOException("文件系统未返回有效的停止标记身份。");

        // Rename changes the pathname and NTFS change time. Neither belongs in this token.
        using var stream = new FileStream(handle, FileAccess.Read);
        var contents = new byte[(int)file.SizeLow];
        stream.ReadExactly(contents);
        using var record = new MemoryStream();
        using var writer = new BinaryWriter(record);
        writer.Write(id.Volume);
        writer.Write(id.IdHigh);
        writer.Write(id.IdLow);
        writer.Write(file.CreatedHigh);
        writer.Write(file.CreatedLow);
        writer.Write(file.WrittenHigh);
        writer.Write(file.WrittenLow);
        writer.Write(file.SizeHigh);
        writer.Write(file.SizeLow);
        writer.Write(contents);
        writer.Flush();
        return Convert.ToHexString(SHA256.HashData(record.ToArray()));
    }
}
