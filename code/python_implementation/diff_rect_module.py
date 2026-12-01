# diff_rect_module.py

"""Time differentiation plus half-wave rectification: the onset detector.

In plain words: rhythm is about when sounds *start*, not how loud they are
overall. This module looks at how much the loudness went up from one sample to
the next and throws away every moment where it went down or stayed the same.
What is left is a spike at each note or drum hit, and silence in between.
"""
import logging

import numpy as np

logger = logging.getLogger(__name__)

def diff_rect(signal):
    """
    Differentiates a signal in time and applies half-wave rectification.

    The operation is sample-based, so unlike the other pipeline stages this one
    needs no sampling frequency.

    Parameters:
        signal (np.ndarray): The input signal (envelope).

    Returns:
        np.ndarray: The differentiated and half-wave rectified signal: same
        length and sample rate as ``signal``, never negative. Each value is how
        much the envelope rose since the previous sample (0 where it fell).

    For example, an envelope [0, 0, 5, 4, 3, 8] becomes [0, 0, 5, 0, 0, 5]:
    two onsets, at the two jumps.
    """
    signal = np.asarray(signal)
    logger.debug("diff_rect: start (len=%d)", signal.size)

    # Differentiate the signal in time
    differentiated_signal = np.diff(signal, prepend=signal[0])
    logger.debug("diff_rect: differentiated (len=%d)", differentiated_signal.size)

    # Half-wave rectification (keep only positive values)
    half_wave_rectified_signal = np.maximum(differentiated_signal, 0)
    logger.debug("diff_rect: half-wave rectified (len=%d, nonzero=%d)",
                 half_wave_rectified_signal.size, int(np.count_nonzero(half_wave_rectified_signal)))

    logger.info("diff_rect: done (len=%d)", half_wave_rectified_signal.size)
    return half_wave_rectified_signal
