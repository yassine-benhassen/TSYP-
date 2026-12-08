/**
 * @file audio.h
 * @brief Spoken prompts (I2S0 PDM -> amplifier module) and the INMP441 microphone (I2S1).
 *
 * Prompts are 8 kHz unsigned 8-bit files on the SDM flash (LittleFS, made by
 * tools/make_prompts.py), each preceded by a two-tone chime. The microphone is only
 * read while the SDM opens an answer window (or an enrolment in s0).
 */
#pragma once

#include <Arduino.h>

/** Mount the prompt files and start both I2S ports. */
void audio_begin(bool *speaker_ok, bool *mic_ok);

/** Start a prompt (chime + file). Returns false if another prompt is playing. */
bool prompt_start(uint8_t id, bool loud);

/** Keep the speaker DMA fed; call every loop. */
void audio_service();

/** Returns true once when the current prompt has finished; *delivered = fully played. */
bool prompt_finished(bool *delivered);

/** Read up to max decimated 8 kHz microphone samples (only while the window is open). */
size_t mic_read(int16_t *out, size_t max);

/** Discard microphone samples buffered outside a window. */
void mic_flush();
