/**
 * @file    chirp_gen.c
 * @brief   LFM Sonar Chirp Generator — Implementation
 *
 * @details Generates a phase-continuous, Hamming-windowed Linear Frequency
 *          Modulated (LFM) chirp and manages DMA-driven single-shot DAC output
 *          on STM32F4VE via TIM6 → DMA1 Stream5 Ch7 → DAC1 CH1.
 */

/* =========================================================================
 * Includes
 * ========================================================================= */

#include "chirp_gen.h"
#include "cos_lut.h"
#include "stm32f4xx_hal.h"
#include <math.h>
#include <string.h>
#include <stddef.h>

/* =========================================================================
 * Private constants
 * ========================================================================= */

#define TWO_PI  6.28318530717958647692f

/* =========================================================================
 * Module-level state
 * ========================================================================= */

__attribute__((aligned(4)))
uint16_t chirp_buffer[CHIRP_BUFFER_LEN];

static volatile uint8_t s_chirp_active = 0U;

/* =========================================================================
 * Private helpers
 * ========================================================================= */

static inline uint16_t clamp_u16(uint32_t v, uint16_t lo, uint16_t hi)
{
    if (v < (uint32_t)lo) return lo;
    if (v > (uint32_t)hi) return hi;
    return (uint16_t)v;
}

/**
 * Fast cosine from the 1024-point table with linear interpolation.
 * Argument is in CYCLES (1.0 = 2*pi rad), so callers skip the 2*pi multiply
 * and cosf()'s range reduction.  Interpolation error <= 4.7e-6; with float32
 * phase rounding the total is about 1.3e-5 (0.03 LSB of the 12-bit DAC), far
 * below DAC quantisation (simulated SQNR 69.2 dB vs 69.5 dB with cosf).
 */
static inline float cos_cycles(float cycles)
{
    float frac = cycles - (float)(int32_t)cycles;       /* -1 < frac < 1 */
    if (frac < 0.0f) frac += 1.0f;                      /*  0 <= frac < 1 */
    const float x  = frac * (float)COS_LUT_SIZE;
    uint32_t    i  = (uint32_t)x;
    if (i >= COS_LUT_SIZE) i = COS_LUT_SIZE - 1U;        /* rounding guard */
    const float fr = x - (float)i;
    return cos_lut[i] + fr * (cos_lut[i + 1U] - cos_lut[i]);
}

static inline float hamming_w(uint32_t n, float inv_nm1)
{
    return 0.54f - 0.46f * cos_cycles((float)n * inv_nm1);
}

/* =========================================================================
 * Public Functions (Fixed Length)
 * ========================================================================= */

void chirp_gen_compute(uint16_t *buffer, uint32_t length, float f0, float f1, float fs)
{
    if (buffer == NULL || length == 0U || fs <= 0.0f || f0 <= 0.0f || f1 <= f0 || f1 > fs / 2.0f) { return; }

    const float N_f = (float)length;
    const float T = (N_f - 1.0f) / fs;
    const float k = (f1 - f0) / T;
    const float dt = 1.0f / fs;
    const float dac_span = (float)(DAC_OUTPUT_MAX - DAC_OUTPUT_MIN);
    const float dac_min_f = (float)DAC_OUTPUT_MIN;
    const float win_denom = TWO_PI / (N_f - 1.0f);

    float phase = 0.0f;
    float f_inst = f0;
    const float df = k * dt;

    for (uint32_t n = 0U; n < length; n++) {
        float s = sinf(phase);
        float w = 0.54f - 0.46f * cosf(win_denom * (float)n);
        float y = s * w;
        float d_f = (y + 1.0f) * 0.5f * dac_span + dac_min_f + 0.5f;
        uint32_t d = (d_f >= 0.0f) ? (uint32_t)d_f : 0U;

        buffer[n] = clamp_u16(d, DAC_OUTPUT_MIN, DAC_OUTPUT_MAX);

        f_inst += df;
        phase += TWO_PI * f_inst * dt;
        if (phase >= TWO_PI) { phase -= TWO_PI; }
    }
}

void chirp_debug_gpio_init(void)
{
    __HAL_RCC_GPIOB_CLK_ENABLE();
    GPIO_InitTypeDef gpio = {0};
    gpio.Pin = CHIRP_DEBUG_GPIO_PIN | CHIRP_HEARTBEAT_GPIO_PIN;
    gpio.Mode = GPIO_MODE_OUTPUT_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_HIGH;
    HAL_GPIO_Init(CHIRP_DEBUG_GPIO_PORT, &gpio);
    HAL_GPIO_WritePin(CHIRP_DEBUG_GPIO_PORT, CHIRP_DEBUG_GPIO_PIN, GPIO_PIN_RESET);
    HAL_GPIO_WritePin(CHIRP_HEARTBEAT_GPIO_PORT, CHIRP_HEARTBEAT_GPIO_PIN, GPIO_PIN_RESET);
}

HAL_StatusTypeDef chirp_fire(DAC_HandleTypeDef *hdac, TIM_HandleTypeDef *htim6)
{
    if (hdac == NULL || htim6 == NULL) { return HAL_ERROR; }
    if (s_chirp_active) { return HAL_BUSY; }

    s_chirp_active = 1U;
    HAL_GPIO_WritePin(CHIRP_DEBUG_GPIO_PORT, CHIRP_DEBUG_GPIO_PIN, GPIO_PIN_SET);

    HAL_StatusTypeDef status = HAL_DAC_Start_DMA(hdac, DAC_CHANNEL_1, (uint32_t *)chirp_buffer, (uint32_t)CHIRP_BUFFER_LEN, DAC_ALIGN_12B_R);
    if (status != HAL_OK) {
        s_chirp_active = 0U;
        HAL_GPIO_WritePin(CHIRP_DEBUG_GPIO_PORT, CHIRP_DEBUG_GPIO_PIN, GPIO_PIN_RESET);
        return HAL_ERROR;
    }

    status = HAL_TIM_Base_Start(htim6);
    if (status != HAL_OK) {
        HAL_DAC_Stop_DMA(hdac, DAC_CHANNEL_1);
        s_chirp_active = 0U;
        HAL_GPIO_WritePin(CHIRP_DEBUG_GPIO_PORT, CHIRP_DEBUG_GPIO_PIN, GPIO_PIN_RESET);
        return HAL_ERROR;
    }
    return HAL_OK;
}

void chirp_dma_complete_cb(DAC_HandleTypeDef *hdac, TIM_HandleTypeDef *htim6)
{
    if (hdac == NULL || htim6 == NULL) { return; }
    HAL_TIM_Base_Stop(htim6);
    HAL_GPIO_WritePin(CHIRP_DEBUG_GPIO_PORT, CHIRP_DEBUG_GPIO_PIN, GPIO_PIN_RESET);
    s_chirp_active = 0U;
}

uint8_t chirp_is_active(void)
{
    return s_chirp_active;
}

/* =========================================================================
 * Public Functions (Dynamic/Variable Modes)
 * ========================================================================= */

/**
 * Clamp the requested pulse to what the buffer can hold BEFORE any sweep-rate
 * math is done.  (Earlier revisions clamped only the sample count but still
 * computed the sweep rate from the requested duration, so long pulses were
 * cut off part-way through the sweep.)  Also clamps amplitude to 0.1-1.0.
 * Returns the number of samples to generate.
 */
static uint32_t clamp_pulse(float *duration_s, float *amplitude, uint32_t min_samples)
{
    const float max_duration_s = (float)CHIRP_BUFFER_LEN / FS_ACTUAL_HZ;
    const float min_duration_s = (float)min_samples / FS_ACTUAL_HZ;

    if (*duration_s > max_duration_s) *duration_s = max_duration_s;
    if (*duration_s < min_duration_s) *duration_s = min_duration_s;
    if (*amplitude > 1.0f) *amplitude = 1.0f;
    if (*amplitude < 0.1f) *amplitude = 0.1f;

    uint32_t samples = (uint32_t)(*duration_s * FS_ACTUAL_HZ);
    if (samples > CHIRP_BUFFER_LEN) samples = CHIRP_BUFFER_LEN;
    if (samples < min_samples) samples = min_samples;
    return samples;
}

uint32_t chirp_gen_compute_var(float f0, float f1, float duration_s, float amplitude)
{
    const uint32_t samples = clamp_pulse(&duration_s, &amplitude, 10U);

    const float k = (f1 - f0) / duration_s;
    const float dt = 1.0f / FS_ACTUAL_HZ;
    const float dac_mid = 2047.5f;
    const float dac_max_span = 2047.0f * amplitude;
    const float inv_nm1 = 1.0f / (float)(samples - 1U);
    const float half_k = 0.5f * k;

    for (uint32_t n = 0; n < samples; n++) {
        float t = n * dt;
        float cycles = t * (f0 + half_k * t);            /* phase / (2*pi) */
        float val = dac_mid + (dac_max_span * hamming_w(n, inv_nm1) * cos_cycles(cycles));

        if (val < 0.0f) val = 0.0f;
        if (val > 4095.0f) val = 4095.0f;
        chirp_buffer[n] = (uint16_t)val;
    }
    return samples;
}

/**
 * Exponential ("geometric") frequency sweep: f(t) = f0 * (f1/f0)^(t/T).
 * Note: this is NOT hyperbolic FM (HFM, linear-period modulation), although
 * it is closer to HFM than LFM and is more Doppler tolerant than LFM.
 */
uint32_t geometric_sweep_compute(float f0, float f1, float duration_s, float amplitude)
{
    const uint32_t samples = clamp_pulse(&duration_s, &amplitude, 10U);

    const float dt = 1.0f / FS_ACTUAL_HZ;
    const float dac_mid = 2047.5f;
    const float dac_max_span = 2047.0f * amplitude;

    const float ln_ratio = logf(f1 / f0);
    const float cyc_coef = (f0 * duration_s) / ln_ratio;      /* phase / (2*pi) */
    const float exp_rate = ln_ratio / duration_s;              /* r^(t/T) = e^(rate*t) */
    const float inv_nm1  = 1.0f / (float)(samples - 1U);

    for (uint32_t n = 0; n < samples; n++) {
        float t = n * dt;
        float cycles = cyc_coef * (expf(exp_rate * t) - 1.0f);

        float val = dac_mid + (dac_max_span * hamming_w(n, inv_nm1) * cos_cycles(cycles));
        if (val < 0.0f) val = 0.0f;
        if (val > 4095.0f) val = 4095.0f;
        chirp_buffer[n] = (uint16_t)val;
    }
    return samples;
}

/**
 * Barker-13 BPSK pulse on a carrier at f0.
 * Uses a RECTANGULAR envelope with short raised-cosine ramps at the two ends
 * (BARKER_RAMP_SAMPLES each).  A full Hamming window must NOT be used here:
 * it weights the chips unequally and destroys the Barker code's -22 dB
 * sidelobe property (simulated PSLR falls to about -6 dB).
 */
uint32_t phase_coded_compute(float f0, float duration_s, float amplitude)
{
    const uint32_t samples = clamp_pulse(&duration_s, &amplitude, 2U * BARKER_RAMP_SAMPLES + 13U);

    const float dt = 1.0f / FS_ACTUAL_HZ;
    const float dac_mid = 2047.5f;
    const float dac_max_span = 2047.0f * amplitude;

    static const int8_t barker13[13] = {1, 1, 1, 1, 1, -1, -1, 1, 1, -1, 1, -1, 1};
    uint32_t samples_per_chip = samples / 13;

    for (uint32_t n = 0; n < samples; n++) {
        float t = n * dt;
        float cycles = f0 * t;

        uint32_t chip_idx = n / samples_per_chip;
        if (chip_idx > 12) chip_idx = 12;

        if (barker13[chip_idx] == -1) {
            cycles += 0.5f;                              /* +pi phase flip */
        }

        /* Rectangular envelope with raised-cosine edges */
        float env = 1.0f;
        if (n < BARKER_RAMP_SAMPLES) {
            env = 0.5f - 0.5f * cos_cycles(0.5f * (float)n / (float)BARKER_RAMP_SAMPLES);
        } else if (n >= samples - BARKER_RAMP_SAMPLES) {
            env = 0.5f - 0.5f * cos_cycles(0.5f * (float)(samples - 1U - n) / (float)BARKER_RAMP_SAMPLES);
        }
        float val = dac_mid + (dac_max_span * env * cos_cycles(cycles));

        if (val < 0.0f) val = 0.0f;
        if (val > 4095.0f) val = 4095.0f;
        chirp_buffer[n] = (uint16_t)val;
    }
    return samples;
}

HAL_StatusTypeDef chirp_fire_var(DAC_HandleTypeDef *hdac, TIM_HandleTypeDef *htim, uint32_t len)
{
    if (hdac == NULL || htim == NULL || len == 0U || len > CHIRP_BUFFER_LEN) { return HAL_ERROR; }
    if (s_chirp_active) { return HAL_BUSY; }   /* previous burst still streaming */

    s_chirp_active = 1U;                       /* cleared by chirp_dma_complete_cb() */
    HAL_GPIO_WritePin(CHIRP_DEBUG_GPIO_PORT, CHIRP_DEBUG_GPIO_PIN, GPIO_PIN_SET);

    HAL_StatusTypeDef status = HAL_DAC_Start_DMA(hdac, DAC_CHANNEL_1, (uint32_t *)chirp_buffer, len, DAC_ALIGN_12B_R);
    if (status != HAL_OK) {
        s_chirp_active = 0U;
        HAL_GPIO_WritePin(CHIRP_DEBUG_GPIO_PORT, CHIRP_DEBUG_GPIO_PIN, GPIO_PIN_RESET);
        return status;
    }

    status = HAL_TIM_Base_Start(htim);
    if (status != HAL_OK) {
        HAL_DAC_Stop_DMA(hdac, DAC_CHANNEL_1);
        s_chirp_active = 0U;
        HAL_GPIO_WritePin(CHIRP_DEBUG_GPIO_PORT, CHIRP_DEBUG_GPIO_PIN, GPIO_PIN_RESET);
    }
    return status;
}
