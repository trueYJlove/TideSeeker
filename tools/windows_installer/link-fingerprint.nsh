; SHA-256 of the exact link bytes. Only remove a Desktop shortcut still
; identical to the one the installer created. Failure to fingerprint is
; conservative: leave the shortcut alone.
!macro DefineLinkHash name
Function ${name}
  Pop $0
  StrCpy $R9 ""
  System::Call 'kernel32::CreateFileW(w r0, i 0x80000000, i 1, p 0, i 3, i 0x00200080, p 0) p.r1'
  StrCmp $1 -1 done
  System::Call 'kernel32::GetFileSize(p r1, *i .r4) i.r2'
  StrCmp $4 0 0 close
  IntCmp $2 0 close close 0
  IntCmp $2 16384 0 0 close
  System::Alloc $2
  Pop $3
  StrCmp $3 0 close
  System::Call 'kernel32::ReadFile(p r1, p r3, i r2, *i .r4, p 0) i.r5'
  StrCmp $5 0 release
  StrCmp $4 $2 0 release
  System::Call 'advapi32::CryptAcquireContextW(*p .r6, p 0, p 0, i 24, i 0xF0000000) i.r5'
  StrCmp $5 0 release
  System::Call 'advapi32::CryptCreateHash(p r6, i 0x800c, p 0, i 0, *p .r7) i.r5'
  StrCmp $5 0 releaseContext
  System::Call 'advapi32::CryptHashData(p r7, p r3, i r2, i 0) i.r5'
  StrCmp $5 0 destroyHash
  System::Alloc 32
  Pop $8
  StrCmp $8 0 destroyHash
  System::Call 'advapi32::CryptGetHashParam(p r7, i 2, p r8, *i 32, i 0) i.r5'
  StrCmp $5 0 freeHash
  System::Call 'crypt32::CryptBinaryToStringW(p r8, i 32, i 0x4000000c, w .R9, *i 65) i.r5'
  StrCmp $5 0 0 freeHash
  StrCpy $R9 ""
freeHash:
  System::Free $8
destroyHash:
  System::Call 'advapi32::CryptDestroyHash(p r7)'
releaseContext:
  System::Call 'advapi32::CryptReleaseContext(p r6, i 0)'
release:
  System::Free $3
close:
  System::Call 'kernel32::CloseHandle(p r1)'
done:
  Push $R9
FunctionEnd
!macroend
