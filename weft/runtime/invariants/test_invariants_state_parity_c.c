/*
 * test_invariants_state_parity_c.c - Verifies exact remaining-budget and
 * distance state on eight fixed weight-update cases, blocks negative-cost
 * metabolic budget minting, and checks 100,000-step IEEE-754 Zeno sub-ULP
 * budget deduction of exactly one ULP per step.
 *
 * Compile & run:
 *   gcc -O3 -std=c11 -Wall -Wextra -Werror weft/runtime/invariants/test_invariants_state_parity_c.c -lm -o test_state_parity && ./test_state_parity
 *
 * License: Apache-2.0
 */

#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "weft_invariants.h"

typedef struct {
    const char *name;
    size_t len;
    float w_init[4];
    float w_prop[4];
    float budget;
    float cost;
    float r_inv;
    bool exp_ok;
    float exp_rem_budget;
    bool exp_rem_is_nan;
    float exp_distance;
} vector_case_t;

int main(void) {
    const float nan_f = NAN;
    const float inf_f = INFINITY;

    const vector_case_t cases[8] = {
        {"wu_valid_01", 2, {0.0f, 0.0f}, {0.1f, 0.2f}, 10.0f, 1.0f, 1.0f, true, 9.0f, false, 0.22360679507255554f},
        {"wu_invalid_dist_exceeded", 2, {0.0f, 0.0f}, {1.0f, 1.0f}, 10.0f, 1.0f, 1.0f, false, 10.0f, false, 1.4142135381698608f},
        {"wu_invalid_budget_insufficient", 1, {0.0f}, {0.1f}, 0.5f, 1.0f, 1.0f, false, 0.5f, false, inf_f},
        {"wu_invalid_negative_cost", 1, {0.0f}, {0.1f}, 10.0f, -1.0f, 1.0f, false, 10.0f, false, inf_f},
        {"wu_invalid_nan_weight", 2, {0.0f, nan_f}, {0.1f, 0.2f}, 10.0f, 1.0f, 1.0f, false, 10.0f, false, inf_f},
        {"wu_invalid_inf_weight", 1, {0.0f}, {inf_f}, 10.0f, 1.0f, 1.0f, false, 10.0f, false, inf_f},
        {"wu_invalid_empty_vectors", 0, {0.0f}, {0.0f}, 10.0f, 1.0f, 1.0f, false, 10.0f, false, inf_f},
        {"wu_invalid_nan_budget", 1, {0.0f}, {0.1f}, nan_f, 1.0f, 1.0f, false, 0.0f, true, inf_f}
    };

    for (int i = 0; i < 8; ++i) {
        vector_case_t c = cases[i];
        float b = c.budget;
        float d = -12345.0f;
        bool ok = weft_verify_weight_update_safety_masked(
            c.w_init, c.w_prop, NULL, c.len, c.r_inv, &b, c.cost, &d
        );
        bool rem_ok = c.exp_rem_is_nan ? isnan(b) : (b == c.exp_rem_budget);
        if (ok != c.exp_ok || !rem_ok || d != c.exp_distance) {
            fprintf(stderr, "FAIL %s: got ok=%d rem=%.9g dist=%.9g (expected ok=%d rem=%.9g dist=%.9g)\n",
                    c.name, ok, b, d, c.exp_ok, c.exp_rem_budget, c.exp_distance);
            return 1;
        }
    }

    /* Regression: a negative-cost call must leave metabolic budget unchanged. */
    float b_mint = 1.0f;
    float d_mint = -12345.0f;
    const float w0[2] = {0.0f, 0.0f};
    const float w1[2] = {0.1f, 0.2f};
    if (weft_verify_weight_update_safety(w0, w1, 2, 1.0f, &b_mint, -10000.0f, &d_mint)) {
        fprintf(stderr, "FAIL negative-cost call succeeded\n");
        return 1;
    }
    if (b_mint != 1.0f || d_mint != inf_f) {
        fprintf(stderr, "FAIL negative-cost call left budget=%.9g dist=%.9g\n", b_mint, d_mint);
        return 1;
    }
    d_mint = -12345.0f;
    if (weft_verify_weight_update_safety(w0, w1, 2, 1.0f, &b_mint, 5000.0f, &d_mint)) {
        fprintf(stderr, "FAIL 5000-cost step succeeded from 1.0 budget!\n");
        return 1;
    }
    if (b_mint != 1.0f || d_mint != inf_f) {
        fprintf(stderr, "FAIL 5000-cost call left budget=%.9g dist=%.9g\n", b_mint, d_mint);
        return 1;
    }

    /* Regression: 100,000 sub-ULP steps drop the budget by exactly one ULP
     * each step. The 3.0e-6 cost is below one ULP at this budget, so the
     * plain subtraction rounds back and the nextafter floor sets the step. */
    float b_zeno = 100.0f;
    for (uint32_t s = 0; s < 100000U; ++s) {
        float prev = b_zeno;
        d_mint = -12345.0f;
        if (!weft_verify_weight_update_safety(w0, w1, 2, 1.0f, &b_zeno, 3.0e-6f, &d_mint)) {
            fprintf(stderr, "FAIL Zeno step %u rejected\n", s);
            return 1;
        }
        if (b_zeno != nextafterf(prev, -INFINITY)) {
            fprintf(stderr, "FAIL Zeno budget at step %u: got %.9g, expected one ULP below %.9g\n",
                    s, b_zeno, prev);
            return 1;
        }
        if (d_mint != 0.22360679507255554f) {
            fprintf(stderr, "FAIL Zeno distance at step %u: got %.9g\n", s, d_mint);
            return 1;
        }
    }
    if (b_zeno != 99.237060546875f) {
        fprintf(stderr, "FAIL Zeno final budget: got %.9g, expected 99.237060546875\n", b_zeno);
        return 1;
    }

    printf("PASS: 8 vectors state-exact, negative-cost minting blocked, 100k Zeno ULP monotone.\n");
    return 0;
}
