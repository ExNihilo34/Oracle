// Optional Windows host for the Oracle Java desktop. Compile /target:winexe /platform:x64.
// The AWT windows belong to this process, so a pinned shortcut can use the same AppUserModelID.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("Oracle")]
[assembly: AssemblyProduct("Oracle")]
[assembly: AssemblyDescription("Oracle desktop for Java 8")]
[assembly: AssemblyVersion("2.156.0.0")]
[assembly: AssemblyFileVersion("2.156.0.0")]

internal static class OracleLauncher
{
    const string Jar = "Oracle-Java-v2.156.0.jar";
    const string AppID = "ExNihilo34.Oracle.Java";
    const uint SystemAndUserDirectories = 0x800 | 0x400;

    [DllImport("kernel32.dll")] static extern bool SetDefaultDllDirectories(uint flags);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true)] static extern IntPtr AddDllDirectory(string path);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)] static extern IntPtr LoadLibraryEx(string path, IntPtr file, uint flags);
    [DllImport("kernel32.dll", CharSet=CharSet.Ansi, ExactSpelling=true)] static extern IntPtr GetProcAddress(IntPtr module, string name);
    [DllImport("shell32.dll", CharSet=CharSet.Unicode, ExactSpelling=true)] static extern int SetCurrentProcessExplicitAppUserModelID(string id);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int MessageBox(IntPtr window, string message, string title, uint flags);

    // Java 8 JNI Invocation API. Option is a pair of native pointers.
    [StructLayout(LayoutKind.Sequential)] struct Init {
        internal int version, count;
        internal IntPtr options;
        internal byte ignoreUnknown;
    }
    delegate int Create(out IntPtr vm, out IntPtr env, ref Init init);
    delegate int Destroy(IntPtr vm);
    delegate IntPtr FindClass(IntPtr env, string name);
    delegate IntPtr GetStaticMethodID(IntPtr env, IntPtr type, string name, string signature);
    delegate IntPtr NewObjectArray(IntPtr env, int length, IntPtr type, IntPtr value);
    delegate IntPtr NewString(IntPtr env, [MarshalAs(UnmanagedType.LPWStr)] string value, int length);
    delegate void SetObjectArrayElement(IntPtr env, IntPtr array, int index, IntPtr value);
    delegate void CallStaticVoidMethodA(IntPtr env, IntPtr type, IntPtr method, ref IntPtr args);
    delegate byte ExceptionCheck(IntPtr env);
    delegate void ExceptionClear(IntPtr env);

    static T Slot<T>(IntPtr instance, int index) where T : class {
        IntPtr address = Marshal.ReadIntPtr(Marshal.ReadIntPtr(instance), index * IntPtr.Size);
        return (T)(object)Marshal.GetDelegateForFunctionPointer(address, typeof(T));
    }

    static IntPtr LoadRuntime(string home) {
        // Resolve relative to the executable only. Never search PATH or the caller's working directory.
        string bin = Path.Combine(home, "bin");
        string jvm = Path.Combine(bin, "server", "jvm.dll");
        if (!File.Exists(jvm) || !File.Exists(Path.Combine(bin, "java.exe")) ||
            !File.Exists(Path.Combine(home, "lib", "rt.jar")) ||
            FileVersionInfo.GetVersionInfo(jvm).FileVersion != "8.0.3210.7")
            return IntPtr.Zero;
        if (AddDllDirectory(bin) == IntPtr.Zero) throw new InvalidOperationException();
        IntPtr module = LoadLibraryEx(jvm, IntPtr.Zero, SystemAndUserDirectories | 0x100);
        if (module == IntPtr.Zero) throw new InvalidOperationException();
        return GetProcAddress(module, "JNI_CreateJavaVM");
    }

    static IntPtr StartVM(IntPtr entry, out IntPtr env) {
        // The working directory was set to the application directory. Using the fixed JAR name
        // also avoids encoding user folder names through the Java 8 ANSI option interface.
        string[] opts = { "-Xmx1024m", "-Dfile.encoding=UTF-8", "-Dswing.aatext=true",
            "-Dawt.useSystemAAFontSettings=on", "-Djava.class.path=" + Jar };
        IntPtr[] data = new IntPtr[2 * opts.Length];
        GCHandle block = GCHandle.Alloc(data, GCHandleType.Pinned);
        try {
            for (int i=0; i<opts.Length; i++) data[2*i] = Marshal.StringToHGlobalAnsi(opts[i]);
            Init init = new Init { version=0x00010008, count=opts.Length, options=block.AddrOfPinnedObject() };
            IntPtr vm;
            Create create = (Create)Marshal.GetDelegateForFunctionPointer(entry, typeof(Create));
            if (create(out vm, out env, ref init) != 0) throw new InvalidOperationException();
            return vm;
        } finally {
            block.Free();
            foreach (IntPtr p in data) if (p != IntPtr.Zero) Marshal.FreeHGlobal(p);
        }
    }

    static void Launch(IntPtr env, string[] args) {
        // The slot numbers are the stable JNI 1.8 function table indices.
        FindClass find = Slot<FindClass>(env, 6);
        IntPtr mainClass = find(env, "oracle/Oracle");
        if (mainClass == IntPtr.Zero) throw new InvalidOperationException();
        IntPtr main = Slot<GetStaticMethodID>(env, 113)(env, mainClass, "main", "([Ljava/lang/String;)V");
        if (main == IntPtr.Zero) throw new InvalidOperationException();
        IntPtr stringClass = find(env, "java/lang/String");
        if (stringClass == IntPtr.Zero) throw new InvalidOperationException();
        IntPtr array = Slot<NewObjectArray>(env, 172)(env, args.Length, stringClass, IntPtr.Zero);
        if (array == IntPtr.Zero) throw new InvalidOperationException();
        for (int i=0; i<args.Length; i++) {
            IntPtr value = Slot<NewString>(env, 163)(env, args[i], args[i].Length);
            if (value == IntPtr.Zero) throw new InvalidOperationException();
            Slot<SetObjectArrayElement>(env, 174)(env, array, i, value);
            if (Slot<ExceptionCheck>(env, 228)(env) != 0) throw new InvalidOperationException();
        }
        Slot<CallStaticVoidMethodA>(env, 143)(env, mainClass, main, ref array);
        if (Slot<ExceptionCheck>(env, 228)(env) != 0) throw new InvalidOperationException();
    }

    static int Main(string[] args) {
        string failure = "Oracle requires the 64-bit Java 8 Update 321 runtime. See README.md.";
        try {
            if (!SetDefaultDllDirectories(SystemAndUserDirectories)) throw new InvalidOperationException();
            string app = AppDomain.CurrentDomain.BaseDirectory;
            if (!File.Exists(Path.Combine(app, Jar))) {
                failure = "Keep Oracle.exe in the same folder as " + Jar + ".";
                throw new FileNotFoundException();
            }
            string runtime = "jre1.8.0_321";
            IntPtr entry = LoadRuntime(Path.GetFullPath(Path.Combine(app,"..","java-tools",runtime)));
            if (entry == IntPtr.Zero) entry = LoadRuntime(Path.Combine(app,runtime));
            if (entry == IntPtr.Zero) entry = LoadRuntime(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Java", runtime));
            if (entry == IntPtr.Zero) throw new InvalidOperationException();
            Directory.SetCurrentDirectory(app);
            failure = "Oracle could not start. Run the Start Oracle Java command file in this folder for details.";
            if (SetCurrentProcessExplicitAppUserModelID(AppID) < 0) throw new InvalidOperationException();
            IntPtr env;
            IntPtr vm = StartVM(entry, out env);
            try { Launch(env, args.Length == 0 ? new string[] { "--desktop-launch" } : args); }
            finally {
                if (Slot<ExceptionCheck>(env, 228)(env) != 0) Slot<ExceptionClear>(env, 17)(env);
                // Wait for non-daemon Java threads even when main returns after opening the desktop.
                Slot<Destroy>(vm, 3)(vm);
            }
            return 0;
        } catch (Exception) {
            if (args.Length == 0) MessageBox(IntPtr.Zero, failure, "Oracle", 0x10);
            else Console.Error.WriteLine(failure);
            return 2;
        }
    }
}
