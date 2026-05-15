// core_engine.cpp - parte critica da engine de clusters em C++
//
// Mantem em DLL nativa pra dificultar engenharia reversa.
// Implementa a formula "faculdade" (validada contra YuClusters ~99.7%)
// e a aritmetica NPS (Normalize Price Step).
//
// COMPILACAO (Windows, MSVC):
//   cl /LD /O2 /MD core_engine.cpp /Fe:core_engine.dll
//
// COMPILACAO (MinGW):
//   g++ -shared -O2 -o core_engine.dll core_engine.cpp -Wl,--out-implib,core_engine.lib
//
// Exporta funcoes via __declspec(dllexport). Python chama via ctypes.
// NAO ha dependencias externas — apenas C++ standard library.
//
// IMPORTANTE: este e o "core protegido". Reverter pra Python perde
// a precisao validada da formula de volume (CLAUDE.md documenta isso).

#include <cstdint>
#include <cmath>
#include <algorithm>

#ifdef _WIN32
    #define DLL_EXPORT __declspec(dllexport)
#else
    #define DLL_EXPORT __attribute__((visibility("default")))
#endif

extern "C" {

// ============================================================
// Volume formula "faculdade" (Herbert / Faculdade Trader)
// ============================================================
// Para CFDs onde TICK_FLAG_BUY/SELL nao existe, infere direcao
// pelo maior deslocamento entre delta_ask e delta_bid.
//
// d_ask = ask - prev_ask
// d_bid = prev_bid - bid
// va = trunc(d_ask / tick_size)
// vb = trunc(d_bid / tick_size)
// volume = max(1, max(|va|, |vb|))
// deal: 1 se maior delta foi positivo, 0 senao
//
// Validado contra YuClusters: ~99.7% match.

DLL_EXPORT int compute_volume_faculdade(
    double ask, double bid,
    double prev_ask, double prev_bid,
    double tick_size,
    int* out_deal)
{
    double d_ask = ask - prev_ask;
    double d_bid = prev_bid - bid;

    // trunc (cast int) — NAO round
    int va = (int)(d_ask / tick_size);
    int vb = (int)(d_bid / tick_size);

    int abs_va = std::abs(va);
    int abs_vb = std::abs(vb);

    int volume = std::max(1, std::max(abs_va, abs_vb));

    if (out_deal) {
        // Direcao pelo maior deslocamento (em modulo)
        if (abs_va >= abs_vb) {
            *out_deal = (d_ask >= 0) ? 1 : 0;
        } else {
            *out_deal = (d_bid >= 0) ? 1 : 0;
        }
    }
    return volume;
}


// ============================================================
// NPS - Normalize Price Step (aritmetica inteira)
// ============================================================
// Evita erros de float em meio passo (0.5).
// idx = (price_pts + step_pts/2) / step_pts
// nps = idx * price_step

DLL_EXPORT double normalize_price_step(double price, double price_step,
                                       double tick_size)
{
    long long price_pts = (long long)std::round(price / tick_size);
    long long step_pts = (long long)std::round(price_step / tick_size);
    if (step_pts <= 0) return price;
    long long idx = (price_pts + step_pts / 2) / step_pts;
    return (double)idx * price_step;
}


// ============================================================
// POC scan - acha indice do nivel com maior (ask+bid) volume
// ============================================================
// Sempre full-loop (nao incremental) — bate com agente poc.md.

DLL_EXPORT int find_poc_index(const long long* asks, const long long* bids,
                              int count)
{
    if (count <= 0 || asks == nullptr || bids == nullptr) return -1;
    long long max_vol = -1;
    int max_idx = 0;
    for (int i = 0; i < count; i++) {
        long long total = asks[i] + bids[i];
        if (total > max_vol) {
            max_vol = total;
            max_idx = i;
        }
    }
    return max_idx;
}


// ============================================================
// Identificacao do build (anti-tamper basico)
// ============================================================
// Cliente verifica se DLL e o build oficial. Cracker que substituir
// a DLL por versao patch precisa replicar esse identificador.

DLL_EXPORT const char* engine_build_id() {
    // Mude essa string a cada release pra invalidar copias antigas
    return "ORACULO_HGR_CORE_v1.0.0_2026";
}


DLL_EXPORT int engine_protocol_version() {
    return 1;  // incrementa quando muda assinatura de funcoes
}

}  // extern "C"
