/* Edge Burn launcher: starts the bundled Python runtime with the app, no console window. */
#include <windows.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE hPrev, PWSTR args, int show)
{
    wchar_t dir[MAX_PATH], py[MAX_PATH * 2], app[MAX_PATH * 2], appdir[MAX_PATH * 2];
    static wchar_t line[32768];
    GetModuleFileNameW(NULL, dir, MAX_PATH);
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;
    swprintf(py, MAX_PATH * 2, L"%ls\\runtime\\pythonw.exe", dir);
    swprintf(app, MAX_PATH * 2, L"%ls\\app\\main.py", dir);
    swprintf(appdir, MAX_PATH * 2, L"%ls\\app", dir);
    /* -E -s: ignore any PYTHON* variables and user site-packages, so another Python install can't interfere */
    swprintf(line, 32768, L"\"%ls\" -E -s \"%ls\" %ls", py, app, args ? args : L"");
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    if (!CreateProcessW(py, line, NULL, NULL, FALSE, 0, NULL, appdir, &si, &pi)) {
        MessageBoxW(NULL, L"Edge Burn could not start: the bundled runtime is missing or damaged.\n"
                          L"Please reinstall Edge Burn.", L"Edge Burn", MB_ICONERROR | MB_OK);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
