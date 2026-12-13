# Division on the 80286

## Implementing DIV and IDIV

Fetch the divisor before checking for a divide error. A word operand at offset `0xFFFF` can fault on the memory read. Once you have the divisor, the operand size determines which registers to use.

| Operand size | Dividend | Quotient | Remainder |
| ------------ | -------- | -------- | --------- |
| Byte         | `AX`       | `AL`       | `AH`        |
| Word         | `DX:AX`    | `AX`       | `DX`        |

For unsigned `DIV`, compare the high half of the dividend (`AH` or `DX`) to the divisor. If the high half is greater than or equal to the divisor, raise a divide error (interrupt 0). This also catches a zero divisor. Otherwise, unsigned division gives you the quotient and remainder directly.

For signed `IDIV`, interpret the whole dividend as a signed value. For word division, that means forming a signed 32-bit value from `DX:AX`. Widen both operands to signed 64-bit temporaries before dividing or taking an absolute value. This lets you handle even `0x80000000` divided by −1 without overflowing on the host.

The following pseudocode gives the register results and fault predictions. The last comparison handles the 286's overflow bug described in the next section.

```text
limit = 1 << (operand_bits - 1)       # 128 for byte, 32768 for word

if divisor == 0:
    raise divide error

quotient = truncate_toward_zero(dividend / divisor)
if -limit <= quotient < limit:
    return quotient, dividend - quotient * divisor

d = abs(divisor)
r = abs(dividend) - (limit * limit + limit * d)
minimum_r = 1 if dividend < 0 else 0

if (dividend < 0) != (divisor < 0) and minimum_r <= r < d:
    return -limit, (-r if dividend < 0 else r)

raise divide error
```

Write both result registers only *after* the division succeeds. On a divide error, the CPU retains the original dividend, even though it has already done enough arithmetic to affect the `FLAGS` it pushes on the stack.

## The 286's Division Bug

If your emulator raises a divide error whenever the signed quotient is too large for `AL`, four tests in [F6.7](v1_real_mode/F6.7.MOO.gz) will fail. 

| index | Test hash                                  | Divisor source   | Initial `AX` | Divisor byte (signed) | Mathematical quotient | Final `AX` |
| ----: | ------------------------------------------ | ---------------- | ---------- | --------------------- | --------------------: | -------- |
|   952 | `0038b4bacfb75535b5da175f619b0812b16d0601` | `[DS:SI]`        | `81C1h`    | `7Ch` (+124)          |                  −260 | `C180h`  |
|  1085 | `de153d1e3812cdb2c9d25272844b4b28a5adc35f` | `DH`             | `8C60h`    | `67h` (+103)          |                  −287 | `E080h`  |
|  2653 | `dce03c62813266bf0ba50e3325fa3898132cad1f` | `BH`             | `B0E3h`    | `1Eh` (+30)           |                  −675 | `E380h`  |
|  4297 | `38a27640b8a9475f75998d2cab801d51eb8bb0b2` | `[DS:BX+SI+3Bh]` | `63B9h`    | `B9h` (−71)           |                  −359 | `3980h`  |

Take test 4297. `AX` contains `0x63B9` (25,529) and the divisor is `0xB9` (−71). The mathematical quotient, rounded toward zero, is −359, which does not fit in a byte. Despite this, the Harris N80C286 used to generate these tests continues to the next instruction with −128 in `AL` and +57 in `AH`. 

### Python Reference Implementation

A Python reference implementation of 286 division is provided for your reference: [division286.py](reference_impl/division286.py)

The Python model calculates the six arithmetic flags. Pass the dividend and the fetched divisor as unsigned bit patterns. For word division, form the dividend with `(dx << 16) | ax` and pass `width=16`. 

Here is test 4297, run from the repository root on Python 3.10 or later:

```python
from reference_impl.division286 import divide

ax = 0x63B9
result = divide(ax, 0xB9, width=8, signed=True)
ax = (result.remainder << 8) | result.quotient
assert ax == 0x3980
```

For `DIV`, pass `signed=False`. On a divide error, catch `DivideError` and read `fault.flags` from the exception. On success, read `result.flags`. The module exports `ARITHMETIC_FLAGS` so you can merge either value with `(old_flags & ~ARITHMETIC_FLAGS) | new_bits`.

### Walking Through Test 4297

The Python reference implementation calculates the signed dividend one bit at a time. This gives you a way to reproduce the recorded result and to inspect your own implementation. The test records the final registers and `FLAGS`. The intermediate values below come from the model.

  1. Start with `AH = 0x63`. Shift in the top bit of `AL = 0xB9`. The partial remainder is now `0xC7` (199).
  2. The operand signs differ, so try adding the divisor byte. `0xC7 + 0xB9 = 0x180`. The carry is one and the dividend sign is zero. Accept the trial, emit a quotient bit of one, and keep the low byte, `0x80`.
  3. Shift in the next dividend bit, a zero. This is an **8-bit shift**. Bit 7 is shifted out, so the next trial starts with a partial remainder of zero. The remaining trials see 0, 1, 3, 7, 14, 28 and 57. None of which produce a carry when added to `0xB9`.
  4. The eight quotient bits are now `10000000`. A negative quotient of magnitude 128 fits in `AL`. The final remainder is 57, giving `AX = 0x3980`, as recorded in the test.

### Checking the Overflow Boundaries

| Boundary case               | Predicted result | Reason                                               |
| --------------------------- | ---------------- | ---------------------------------------------------- |
| `AX=FF80h` divided by `01h` | `AX=0080h`       | Ordinary −128 fits.                                  |
| `AX=0080h` divided by `01h` | `#DE`            | Ordinary +128 overflows.                             |
| `AX=4080h` divided by `FFh` | `AX=0080h`       | First trial +128, positive dividend, zero remainder. |
| `AX=BF80h` divided by `01h` | `#DE`            | Reversing both signs gives a first trial of +127.    |

For example, `AX=7F00h` divided by `82h` (−126) has a mathematical quotient of −258. The rule predicts `AX=0080h`, since `7F00h = 4000h + 128 × 126` leaves a remainder of zero.

The same reconstruction predicts that word `IDIV` of `DX:AX=4000:8000h` by `FFFFh` (−1) completes with `AX=8000h` and `DX=0000h`. The four anomalous records in the published suite establish the byte case. The word example is a prediction.

## `FLAGS` and Divide Errors

The six arithmetic flags are architecturally undefined. The Harris 286 used for these tests produces the following values. For `SF`, `ZF`, and `PF`, use the returned remainder on success, the corrected trial remainder on an `IDIV` fault, and the final subtraction result on a `DIV` fault.

- `AF` is set on success and on an `IDIV` fault. On a `DIV` fault, it records a borrow from bit 4 in the final subtraction.
- `SF` is the top bit of the byte or word result.
- `ZF` is set if the entire byte or word result is zero.
- `PF` is set if the low byte of the result contains an even number of set bits.
- `CF` is set on successful `IDIV` if the divisor is positive. On successful `DIV`, it is set if the quotient is even or if the unsigned sum of remainder and divisor exceeds the operand-width mask. This follows from adding the divisor back to the low bits of the final trial difference. On an `IDIV` fault, use the carry from the final correction addition or the borrow from the final correction subtraction, even if the divider discards the trial result. On a `DIV` fault, use the borrow from the final subtraction.
- `OF` equals `CF` on success and on an `IDIV` fault. On a `DIV` fault, it records signed overflow in the final subtraction.

### Calculating the FLAGS on the Stack

Signed `IDIV` corrects the remainder before checking the quotient. If your implementation uses magnitudes, the correction carry or borrow for `CF` is `(restored_remainder < divisor_magnitude) XOR divisor_negative`. Use the unsigned restored remainder **before** the add-one correction.

For an unsigned `DIV` fault, start with the unsigned high half of the dividend. Process the top `width - 1` bits of the low half, most significant first. For each bit, subtract the divisor if it fits, then shift in the bit, retaining `width + 1` bits. Take the low `width` bits of that partial remainder and perform an operand-width `SUB` of the divisor. All six flags on the stack come from this subtraction.

### Exception Delivery

The dividend registers retain their input values. In real mode, the CPU pushes `FLAGS`, `CS`, and the `IP` of the faulting instruction's first byte (including any prefix), clears `IF` and `TF`, and enters vector `0` with no error code. 

If you are masking undefined flags, the SST metadata provides a comparison mask of `F72Ah`. The faulting test should contain an `EXCP` chunk that identifies the `FLAGS` address on the stack. Apply the mask to the flag value on the stack as well as final architectural `FLAGS`. [SST metadata](v1_real_mode/metadata.json) [SST exception format](README.md#exception-format)

## Test Coverage

The last column counts tests that took a general protection fault while fetching a word at offset `0xFFFF`, before division began.

| Test file                        | Instruction | Completed | Divide error | Operand fetch fault |
| -------------------------------- | ----------- | --------: | -----------: | ------------------: |
| [F6.6](v1_real_mode/F6.6.MOO.gz) | Byte DIV    |     2,419 |        2,581 |                   0 |
| [F6.7](v1_real_mode/F6.7.MOO.gz) | Byte IDIV   |     1,943 |        3,057 |                   0 |
| [F7.6](v1_real_mode/F7.6.MOO.gz) | Word DIV    |     2,366 |        2,601 |                  33 |
| [F7.7](v1_real_mode/F7.7.MOO.gz) | Word IDIV   |     1,776 |        3,191 |                  33 |
| **Total**                        |             | **8,504** |   **11,430** |              **66** |
