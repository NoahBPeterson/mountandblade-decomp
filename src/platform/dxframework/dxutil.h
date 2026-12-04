//-----------------------------------------------------------------------------
// File: DXUtil.h
//
// Desc: Helper functions and typing shortcuts for DirectX programming
//       (DirectX 9 SDK sample framework, as linked into Mount & Blade 1.011).
//       Only the parts the game links are declared.
//-----------------------------------------------------------------------------
#ifndef DXUTIL_H
#define DXUTIL_H

#include <windows.h>
#include <tchar.h>

#ifndef SAFE_DELETE
#define SAFE_DELETE(p)       { if(p) { delete (p);     (p)=NULL; } }
#define SAFE_DELETE_ARRAY(p) { if(p) { delete[] (p);   (p)=NULL; } }
#define SAFE_RELEASE(p)      { if(p) { (p)->Release(); (p)=NULL; } }
#endif

//-----------------------------------------------------------------------------
// Name: DXUtil_Timer()
// Desc: Performs timer operations. Use the following commands:
//          TIMER_RESET           - to reset the timer
//          TIMER_START           - to start the timer
//          TIMER_STOP            - to stop (or pause) the timer
//          TIMER_ADVANCE         - to advance the timer by 0.1 seconds
//          TIMER_GETABSOLUTETIME - to get the absolute system time
//          TIMER_GETAPPTIME      - to get the current time
//          TIMER_GETELAPSEDTIME  - to get the time that elapsed between
//                                  TIMER_GETELAPSEDTIME calls
//-----------------------------------------------------------------------------
enum TIMER_COMMAND { TIMER_RESET, TIMER_START, TIMER_STOP, TIMER_ADVANCE,
                     TIMER_GETABSOLUTETIME, TIMER_GETAPPTIME, TIMER_GETELAPSEDTIME };
FLOAT __stdcall DXUtil_Timer( TIMER_COMMAND command );                         // 0x407660

//-----------------------------------------------------------------------------
// UNICODE support for converting between CHAR, TCHAR, and WCHAR strings
//-----------------------------------------------------------------------------
HRESULT DXUtil_ConvertAnsiStringToGenericCch( TCHAR* tstrDestination, const CHAR* strSource,
                                              int cchDestChar );               // 0x407a30

//-----------------------------------------------------------------------------
// Name: ArrayListType
// Desc: Indicates how data should be stored in a CArrayList
//-----------------------------------------------------------------------------
enum ArrayListType
{
    AL_VALUE,       // entry data is copied into the list
    AL_REFERENCE,   // entry pointers are copied into the list
};

//-----------------------------------------------------------------------------
// Name: CArrayList
// Desc: A growable array (0x14 bytes)
//-----------------------------------------------------------------------------
class CArrayList
{
protected:
    ArrayListType m_ArrayListType;      // +0x00
    void* m_pData;                      // +0x04
    UINT m_BytesPerEntry;               // +0x08
    UINT m_NumEntries;                  // +0x0c
    UINT m_NumEntriesAllocated;         // +0x10

public:
    CArrayList( ArrayListType Type, UINT BytesPerEntry = 0 );   // 0x407a70
    ~CArrayList( void );                                        // 0x407aa0
    HRESULT Add( void* pEntry );                                // 0x407ab0
    void* GetPtr( UINT Entry );                                 // 0x407ba0
    bool Contains( void* pEntryData );                          // 0x407bc0
    UINT Count( void ) { return m_NumEntries; }
    void Clear( void ) { m_NumEntries = 0; }
};

//-----------------------------------------------------------------------------
// Name: CValueList / CReferenceList
// Desc: Typed views of a CArrayList (the same 0x14 bytes, no extra state): a
//       list of T values (AL_VALUE) or of T pointers (AL_REFERENCE). Every
//       call goes through the CArrayList functions at 0x407a70..0x407bc0. The lists are heap-allocated
//       as `static_cast<CValueList<T>*>(new CArrayList(AL_VALUE, sizeof(T)))` (d3denumeration.cpp): the original's
//       new-expression is the base constructor's own call, whose returned this stays in eax; an inlined wrapper
//       constructor keeps the result in a copy register (a mov edi, eax). The base is public for that cast.
//-----------------------------------------------------------------------------
template <class T>
class CValueList : public CArrayList
{
public:
    CValueList( void ) : CArrayList( AL_VALUE, sizeof( T ) ) {}
    __forceinline HRESULT Add( T* pEntry ) { return CArrayList::Add( pEntry ); }
    __forceinline T* GetPtr( UINT Entry ) { return static_cast<T*>( CArrayList::GetPtr( Entry ) ); }
    __forceinline bool Contains( T* pEntry ) { return CArrayList::Contains( pEntry ); }
    using CArrayList::Count;
    using CArrayList::Clear;
};

template <class T>
class CReferenceList : public CArrayList
{
public:
    CReferenceList( void ) : CArrayList( AL_REFERENCE ) {}
    __forceinline HRESULT Add( T* pEntry ) { return CArrayList::Add( pEntry ); }
    __forceinline T* GetPtr( UINT Entry ) { return static_cast<T*>( CArrayList::GetPtr( Entry ) ); }
    CArrayList* Array( void ) { return this; }   // the untyped list, for a GetPtr that is a real call (0x407ba0) rather than the inlined typed wrapper
    using CArrayList::Count;
    using CArrayList::Clear;
};
#endif // DXUTIL_H
