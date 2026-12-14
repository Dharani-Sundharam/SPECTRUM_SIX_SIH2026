/* USER CODE BEGIN Header */
/**
  * @file           : main.c
  * @brief          : Main program body
  */
/* USER CODE END Header */

#include "main.h"
#include "adc.h"
#include "dac.h"
#include "dma.h"
#include "tim.h"
#include "usart.h"
#include "gpio.h"

/* USER CODE BEGIN Includes */
#include "chirp_gen.h"
#include "sensors.h"
#include <stdio.h>
#include <string.h>
/* USER CODE END Includes */

/* USER CODE BEGIN PTD */
/* 0 = LFM Chirp, 1 = Geometric Sweep, 2 = Phase-Coded */
volatile uint8_t modulation_mode = 0;
/* USER CODE END PTD */

/* USER CODE BEGIN PD */
/* 1 = bench preset mode: each K0 press fires the NEXT entry of bench_presets[]
 *     (pots ignored), K1 jumps back to preset 0.  Gives known, repeatable
 *     settings for the oscilloscope measurements.
 * 0 = normal mode: pots set the pulse, K1 cycles the modulation.          */
#define BENCH_PRESET_MODE 1
/* USER CODE END PD */
/* USER CODE BEGIN PFP */
void SystemClock_Config(void);
static void debug_print_params(ChirpParams p);
/* USER CODE END PFP */
/* USER CODE BEGIN PM */
/* USER CODE END PM */

/* USER CODE BEGIN PV */
#if BENCH_PRESET_MODE
typedef struct { uint8_t mode; float f0, f1, duration, amplitude; } BenchPreset;
/* mode: 0 = LFM, 1 = exponential sweep, 2 = Barker-13 (f1 unused) */
static const BenchPreset bench_presets[] = {
    {0, 100e3f, 150e3f, 2.0e-3f, 1.0f},   /* 0: LFM narrow, 2 ms            */
    {0, 100e3f, 500e3f, 2.0e-3f, 1.0f},   /* 1: LFM wide, 2 ms              */
    {1, 100e3f, 500e3f, 2.0e-3f, 1.0f},   /* 2: exponential wide, 2 ms      */
    {2, 100e3f, 100e3f, 2.0e-3f, 1.0f},   /* 3: Barker-13, 100 kHz, 2 ms    */
    {0, 100e3f, 500e3f, 5.0e-3f, 1.0f},   /* 4: LFM wide, 5 ms (full buffer)*/
    {0, 100e3f, 500e3f, 2.0e-3f, 0.5f},   /* 5: LFM wide, 2 ms, A = 0.5     */
    {0, 100e3f, 500e3f, 2.0e-3f, 0.1f},   /* 6: LFM wide, 2 ms, A = 0.1     */
};
#define N_PRESETS (sizeof(bench_presets) / sizeof(bench_presets[0]))
static uint32_t preset_idx = 0;
#endif
/* USER CODE END PV */

/* USER CODE BEGIN PFP */
static void debug_print_params(ChirpParams p);
/* USER CODE END PFP */

/* USER CODE BEGIN 0 */
static void debug_print_params(ChirpParams p)
{
    char buf[160];
    int f0_khz  = (int)(p.f0 / 1000.0f);
    int f1_khz  = (int)(p.f1 / 1000.0f);
    int dur_us  = (int)(p.duration * 1000000.0f);
    int amp_pct = (int)(p.amplitude * 100.0f);

    int len = snprintf(buf, sizeof(buf),
        "raw1=%4lu raw2=%4lu raw3=%4lu  |  f0=%dkHz f1=%dkHz dur=%dus amp=%d%% mode=%d\r\n",
        (unsigned long)p.raw1, (unsigned long)p.raw2, (unsigned long)p.raw3,
        f0_khz, f1_khz, dur_us, amp_pct, modulation_mode);

    HAL_UART_Transmit(&huart1, (uint8_t *)buf, len, 100);
}

/* DWT cycle counter: used to measure pulse-synthesis time (bench item). */
static void cycle_counter_init(void)
{
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0U;
    DWT->CTRL  |= DWT_CTRL_CYCCNTENA_Msk;
}

static void debug_print_timing(uint32_t synth_cycles, uint32_t n_samples, uint32_t heartbeat_toggles)
{
    char buf[128];
    unsigned long synth_us = (unsigned long)(synth_cycles / (SystemCoreClock / 1000000U));
    int len = snprintf(buf, sizeof(buf),
        "  synth=%luus (%lu cycles)  N=%lu samples  heartbeat_toggles_during_burst=%lu\r\n",
        synth_us, (unsigned long)synth_cycles, (unsigned long)n_samples,
        (unsigned long)heartbeat_toggles);
    HAL_UART_Transmit(&huart1, (uint8_t *)buf, len, 100);
}
/* USER CODE END 0 */

int main(void)
{
  /* USER CODE BEGIN 1 */
  /* USER CODE END 1 */

  HAL_Init();
  SystemClock_Config();

  MX_GPIO_Init();
  MX_DMA_Init();
  MX_DAC_Init();
  MX_TIM6_Init();
  MX_ADC1_Init();
  MX_USART1_UART_Init();

  /* USER CODE BEGIN 2 */
  /* K1 mode button (PE3): MX_GPIO_Init() only configures K0 (PE4), which left
   * PE3 floating so the mode changed by itself.  Give it the same pull-up.   */
  {
      GPIO_InitTypeDef k1 = {0};
      k1.Pin  = GPIO_PIN_3;
      k1.Mode = GPIO_MODE_INPUT;
      k1.Pull = GPIO_PULLUP;
      HAL_GPIO_Init(GPIOE, &k1);
  }

  sensors_init(&hadc1);
  chirp_debug_gpio_init();
  cycle_counter_init();

  chirp_gen_compute(chirp_buffer, CHIRP_BUFFER_LEN, CHIRP_F0_HZ, CHIRP_F1_HZ, FS_ACTUAL_HZ);

  {
      const char *boot_msg = "\r\n--- Sonar Chirp firmware booted, UART OK ---\r\n";
      HAL_UART_Transmit(&huart1, (uint8_t *)boot_msg, strlen(boot_msg), 100);
  }
  /* USER CODE END 2 */

  /* USER CODE BEGIN WHILE */
  while (1)
  {
    /* USER CODE END WHILE */

    /* USER CODE BEGIN 3 */

    /* --- K1 Button on PE3: Mode Selector --- */
    if (HAL_GPIO_ReadPin(GPIOE, GPIO_PIN_3) == GPIO_PIN_RESET)
    {
        HAL_Delay(50); /* Debounce */
        if (HAL_GPIO_ReadPin(GPIOE, GPIO_PIN_3) == GPIO_PIN_RESET)
        {
#if BENCH_PRESET_MODE
            preset_idx = 0;                       /* K1 = back to preset 0 */
#else
            modulation_mode++;
            if (modulation_mode > 2) {
                modulation_mode = 0;
            }
#endif
            /* Wait for button release */
            while (HAL_GPIO_ReadPin(GPIOE, GPIO_PIN_3) == GPIO_PIN_RESET) {}
        }
    }

    /* --- K0 Button on PE4: Fire Waveform --- */
    if (HAL_GPIO_ReadPin(GPIOE, GPIO_PIN_4) == GPIO_PIN_RESET)
    {
        while (HAL_GPIO_ReadPin(GPIOE, GPIO_PIN_4) == GPIO_PIN_RESET) {}

        ChirpParams p = sensors_read();
#if BENCH_PRESET_MODE
        {
            const BenchPreset *bp = &bench_presets[preset_idx];
            modulation_mode = bp->mode;
            p.f0 = bp->f0;  p.f1 = bp->f1;
            p.duration = bp->duration;  p.amplitude = bp->amplitude;
            preset_idx = (preset_idx + 1U) % N_PRESETS;
        }
#endif
        debug_print_params(p);

        /* Let the shared ADC/DAC analog rail settle */
        HAL_Delay(2);

        uint32_t len = 0;
        const uint32_t t_start = DWT->CYCCNT;

        switch(modulation_mode) {
            case 0:
                len = chirp_gen_compute_var(p.f0, p.f1, p.duration, p.amplitude);
                break;
            case 1:
                len = geometric_sweep_compute(p.f0, p.f1, p.duration, p.amplitude);
                break;
            case 2:
                len = phase_coded_compute(p.f0, p.duration, p.amplitude);
                break;
        }

        const uint32_t synth_cycles = DWT->CYCCNT - t_start;

        HAL_StatusTypeDef ret = chirp_fire_var(&hdac, &htim6, len);

        if (ret != HAL_OK && ret != HAL_BUSY)
        {
            Error_Handler();
        }

        /* CPU-free proof: the DMA streams the burst while the core keeps
         * toggling PB1 here.  Probe PB1 together with the PB0 gate.        */
        uint32_t toggles = 0U;
        while (chirp_is_active())
        {
            HAL_GPIO_TogglePin(CHIRP_HEARTBEAT_GPIO_PORT, CHIRP_HEARTBEAT_GPIO_PIN);
            toggles++;
        }
        HAL_GPIO_WritePin(CHIRP_HEARTBEAT_GPIO_PORT, CHIRP_HEARTBEAT_GPIO_PIN, GPIO_PIN_RESET);

        debug_print_timing(synth_cycles, len, toggles);
    }
  }
  /* USER CODE END 3 */
}

void SystemClock_Config(void)
{
  RCC_OscInitTypeDef RCC_OscInitStruct = {0};
  RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};

  __HAL_RCC_PWR_CLK_ENABLE();
  __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE1);

  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_HSE;
  RCC_OscInitStruct.HSEState = RCC_HSE_ON;
  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_ON;
  RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_HSE;
  RCC_OscInitStruct.PLL.PLLM = 8;
  RCC_OscInitStruct.PLL.PLLN = 336;
  RCC_OscInitStruct.PLL.PLLP = RCC_PLLP_DIV2;
  RCC_OscInitStruct.PLL.PLLQ = 4;
  if (HAL_RCC_OscConfig(&RCC_OscInitStruct) != HAL_OK)
  {
    Error_Handler();
  }

  RCC_ClkInitStruct.ClockType = RCC_CLOCKTYPE_HCLK|RCC_CLOCKTYPE_SYSCLK
                              |RCC_CLOCKTYPE_PCLK1|RCC_CLOCKTYPE_PCLK2;
  RCC_ClkInitStruct.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
  RCC_ClkInitStruct.AHBCLKDivider = RCC_SYSCLK_DIV1;
  RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV4;
  RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV2;

  if (HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_5) != HAL_OK)
  {
    Error_Handler();
  }
}

/* USER CODE BEGIN 4 */
void HAL_DAC_ConvCpltCallbackCh1(DAC_HandleTypeDef *hdac)
{
    chirp_dma_complete_cb(hdac, &htim6);
}
/* USER CODE END 4 */

void Error_Handler(void)
{
  /* USER CODE BEGIN Error_Handler_Debug */
  __disable_irq();
  while (1)
  {
  }
  /* USER CODE END Error_Handler_Debug */
}

#ifdef  USE_FULL_ASSERT
void assert_failed(uint8_t *file, uint32_t line)
{
  /* USER CODE BEGIN 6 */
  /* USER CODE END 6 */
}
#endif /* USE_FULL_ASSERT */
