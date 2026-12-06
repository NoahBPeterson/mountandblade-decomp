// patches/play/frame_limiter.cpp: the frame limiter sleeps instead of spinning, and can't hang (patch set "play"; ticket 028).
//
// Changes behaviour on purpose. M&B's addition to the SDK's Render3DEnvironment (d3dapp.cpp) waits for the frame cap with
// `while (elapsed < m_fMinFrameTime) elapsed += DXUtil_Timer(TIMER_GETELAPSEDTIME);`:
//   - it spins a core flat out (about 29% of all samples at the 120 fps cap in a profiled session);
//   - with the timer stopped (File > Go/stop, Single step; or whatever else stopped it: a 2026-12-06 session hung on the new-game
//     character sheet without touching the menu) every call returns 0 and the loop never ends.
// Here the wait sleeps for all but the last ~2 ms (timeBeginPeriod(1) once), and gives up after 1 s of wall-clock time. The
// first time it gives up it appends the state to limiter_stuck.txt in the game folder, so the cause of the hang can be found.
// The rest of the body is the faithful one (src/platform/dxframework/d3dapp.cpp, byte-exact there).
//
// @ replaces 0x402430
#define _MBCS
#include <windows.h>
#include <mmsystem.h>
#include <stdio.h>
#include <d3d9.h>
#include "platform/dxframework/dxutil.h"
#include "platform/dxframework/d3denumeration.h"
#include "platform/dxframework/d3dsettings.h"
#include "platform/dxframework/d3dapp.h"

#pragma comment(lib, "winmm.lib")

HRESULT CD3DApplication::Render3DEnvironment()
{
    HRESULT hr;

    if( m_bDeviceLost )
    {
        if( FAILED( hr = m_pd3dDevice->TestCooperativeLevel() ) )
        {
            if( D3DERR_DEVICELOST == hr )
                return S_OK;
            if( D3DERR_DEVICENOTRESET == hr )
            {
                if( m_bWindowed )
                {
                    D3DAdapterInfo* pAdapterInfo = m_d3dSettings.PAdapterInfo();
                    m_pD3D->GetAdapterDisplayMode( pAdapterInfo->AdapterOrdinal, &m_d3dSettings.Windowed_DisplayMode );
                    m_d3dpp.BackBufferFormat = m_d3dSettings.Windowed_DisplayMode.Format;
                }
                if( FAILED( hr = Reset3DEnvironment() ) )
                    return hr;
            }
            return hr;
        }
        m_bDeviceLost = false;
    }

    FLOAT fAppTime        = DXUtil_Timer( TIMER_GETAPPTIME );
    FLOAT fElapsedAppTime = DXUtil_Timer( TIMER_GETELAPSEDTIME );
    if( ( 0.0f == fElapsedAppTime ) && m_bFrameMoving )
        return S_OK;

    // play: the frame limiter sleeps, and gives up after 1 s
    if( fElapsedAppTime < m_fMinFrameTime )
    {
        static bool period_set = false;
        if( !period_set )
        {
            timeBeginPeriod( 1 );
            period_set = true;
        }
        DWORD t0 = timeGetTime();
        FLOAT abs0 = DXUtil_Timer( TIMER_GETABSOLUTETIME );
        FLOAT last = 0.0f;
        while( fElapsedAppTime < m_fMinFrameTime )
        {
            FLOAT left = m_fMinFrameTime - fElapsedAppTime;
            if( left > 0.002f )
                Sleep( (DWORD)( left * 1000.0f ) - 1 );
            last = DXUtil_Timer( TIMER_GETELAPSEDTIME );
            fElapsedAppTime += last;
            if( timeGetTime() - t0 > 1000 )
            {
                static int logged = 0;
                FILE* f = logged++ < 5 ? fopen( "limiter_stuck.txt", "a" ) : NULL;
                if( f )
                {
                    fprintf( f, "frame limiter stuck 1 s: min_frame_time %g elapsed %g last_delta %g abs_time %.3f -> %.3f "
                                "frame_moving %d single_step %d active %d device_lost %d\n",
                             m_fMinFrameTime, fElapsedAppTime, last, abs0, DXUtil_Timer( TIMER_GETABSOLUTETIME ),
                             (int)m_bFrameMoving, (int)m_bSingleStep, (int)m_bActive, (int)m_bDeviceLost );
                    fclose( f );
                }
                break;
            }
        }
    }

    if( m_bFrameMoving || m_bSingleStep )
    {
        m_fTime        = fAppTime;
        m_fElapsedTime = fElapsedAppTime;
        if( FAILED( hr = FrameMove() ) )
            return hr;
        m_bSingleStep = false;
    }

    if( FAILED( hr = Render() ) )
        return hr;

    UpdateStats();

    hr = m_pd3dDevice->Present( NULL, NULL, NULL, NULL );
    if( D3DERR_DEVICELOST == hr )
        m_bDeviceLost = true;

    return S_OK;
}
