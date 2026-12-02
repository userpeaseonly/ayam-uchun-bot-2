"""Rasch partial-credit model, normal MML/MAP item steps and EAP persons.

Pk(theta) is proportional to exp(k*theta - sum(steps[:k])). A weak N(0,3)
step prior keeps unobserved categories finite; this regularization is disclosed
in the versioned snapshot. Binary-only exams retain their original estimator.
"""

from collections import Counter
from math import exp, fsum, log, sqrt

from services.rasch import NODES, LOG_WEIGHTS, _posterior

VERSION = 'rasch-pcm-map-eap-1'
STEP_SD = 3.0


def probabilities(theta, steps):
    logits = [0.0]
    for step in steps:
        logits.append(logits[-1] + theta - step)
    peak = max(logits)
    masses = [exp(x - peak) for x in logits]
    total = fsum(masses)
    return [x / total for x in masses]


def _log_normalizer(theta, steps):
    values = [0.0]
    for step in steps:
        values.append(values[-1] + theta - step)
    peak = max(values)
    return peak + log(fsum(exp(x - peak) for x in values))


def _kernel(steps):
    return [w - fsum(_log_normalizer(x, s) for s in steps) for x, w in zip(NODES, LOG_WEIGHTS)]


def calibrate(responses, *, maxima, max_iterations=400, tolerance=1e-6):
    n, m = len(responses), len(maxima)
    if any(type(cap) is not int or cap < 1 for cap in maxima) or any(
        len(row) != m or any(type(x) is not int or not 0 <= x <= cap for x, cap in zip(row, maxima))
        for row in responses
    ):
        raise ValueError('PCM requires complete integer categories within each item maximum')
    used = [j for j in range(m) if len({row[j] for row in responses}) > 1]
    scores = [sum(row[j] for j in used) for row in responses]
    frequency = Counter(scores)
    warnings = ['regularized_steps']
    if n < 100:
        warnings.append('small_cohort')
    if len(used) < 20:
        warnings.append('short_test')
    if len(used) != m:
        warnings.append('extreme_items')
    if any(len({r[j] for r in responses}) < maxima[j] + 1 for j in used):
        warnings.append('sparse_categories')
    result = dict(version=VERSION, method='normal_mml_map_pcm_eap', status='unavailable',
        population='session', prior=dict(mean=0, sd=1), step_prior=dict(mean=0, sd=STEP_SD),
        quadrature=dict(min=-7, max=7, step=0.125), participants=n, items_count=m,
        informative_items=len(used), warnings=warnings, converged=False, iterations=0,
        mean=None, sd=None, eap_reliability=None,
        items=[dict(correct=sum(r[j] == cap for r in responses), maximum=cap,
                    difficulty=None, thresholds=None, infit=None,
                    status='estimated' if j in used else 'extreme') for j, cap in enumerate(maxima)],
        persons=[dict(raw=sum(row), raw_credit=fsum(x / cap for x, cap in zip(row, maxima)),
                      theta=None, se=None, score=None) for row in responses])
    if not used or len(frequency) < 2:
        warnings.append('no_variation')
        return result
    steps = [[0.0] * maxima[j] for j in used]
    observed = [[sum(row[j] >= k for row in responses) for k in range(1, maxima[j] + 1)] for j in used]
    precision = 1 / STEP_SD ** 2
    for iteration in range(max_iterations):
        kernel = _kernel(steps)
        posteriors = {s: _posterior(s, kernel) for s in frequency}
        weights = [fsum(frequency[s] * p[k] for s, p in posteriors.items()) for k in range(len(NODES))]
        largest = 0.0
        for index, item_steps in enumerate(steps):
            before = item_steps[:]
            # Coordinate Newton updates maximize the concave penalized M-step.
            for _ in range(35):
                movement = 0.0
                for k in range(len(item_steps)):
                    tails = [fsum(probabilities(theta, item_steps)[k + 1:]) for theta in NODES]
                    gradient = fsum(w * p for w, p in zip(weights, tails)) - observed[index][k] - precision * item_steps[k]
                    information = fsum(w * p * (1 - p) for w, p in zip(weights, tails)) + precision
                    delta = max(-1, min(1, gradient / information))
                    item_steps[k] += delta
                    movement = max(movement, abs(delta))
                if movement < tolerance / 10:
                    break
            largest = max(largest, max(abs(a - b) for a, b in zip(before, item_steps)))
        result['iterations'] = iteration + 1
        if largest < tolerance:
            result['converged'] = True
            break
    if not result['converged']:
        warnings.append('nonconvergence')
        return result
    kernel = _kernel(steps)
    estimates = {}
    for score in frequency:
        posterior = _posterior(score, kernel)
        theta = fsum(w * x for w, x in zip(posterior, NODES))
        se = sqrt(fsum(w * (x - theta) ** 2 for w, x in zip(posterior, NODES)))
        estimates[score] = theta, se
    mean = fsum(estimates[s][0] for s in scores) / n
    variance = fsum((estimates[s][0] - mean) ** 2 for s in scores) / n
    sd = sqrt(variance)
    if sd < 1e-8:
        warnings.append('no_variation')
        return result
    reliability = variance / (variance + fsum(estimates[s][1] ** 2 for s in scores) / n)
    result.update(status='provisional', mean=mean, sd=sd, eap_reliability=reliability)
    if reliability < .7:
        warnings.append('low_reliability')
    for person, s in zip(result['persons'], scores):
        theta, se = estimates[s]
        person.update(theta=theta, se=se, score=50 + 10 * (theta - mean) / sd)
    for index, j in enumerate(used):
        numerator = denominator = 0.0
        for row, s in zip(responses, scores):
            p = probabilities(estimates[s][0], steps[index])
            expected = fsum(k * mass for k, mass in enumerate(p))
            numerator += (row[j] - expected) ** 2
            denominator += fsum(mass * (k - expected) ** 2 for k, mass in enumerate(p))
        infit = numerator / denominator if denominator else None
        result['items'][j].update(thresholds=steps[index], difficulty=fsum(steps[index]) / len(steps[index]), infit=infit)
        if infit is not None and infit > 1.5 and 'item_misfit' not in warnings:
            warnings.append('item_misfit')
    return result
