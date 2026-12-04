from config_params import GOVERNOR_TIMEOUT, LOW_MAG_GAIN, LOW_MAG_EXP_TIME, LOW_MAG_GAIN_DA, LOW_MAG_EXP_TIME_DA
from ophyd.utils.errors import StatusTimeoutError, WaitTimeoutError
import ophyd
from ophyd import StatusBase
from beamline_support import setPvValFromDescriptor as setPvDesc
import daq_utils
from daq_utils import getBlConfig
import logging
logger = logging.getLogger(__name__)
import time
import math

def set_with_retry(sig, value, *, timeout=None, retries=20, delay=0.5):
    for attempt in range(retries):
        try:
            st = sig.set(value, timeout=timeout)
            # optional: wait here if you want to block until done
            # st.wait(timeout=timeout)
            return st
        except RuntimeError as exc:
            msg = "Another set() call is still in progress"
            if msg not in str(exc):
                raise
            time.sleep(delay)

    requested = float(value)
    logger.warning(
        "%s: set busy after %d retries; using put/get for %r",
        sig.pvname, retries, requested,
    )
    try:
        sig.put(
            requested, wait=True, use_complete=True,
            timeout=5.0, connection_timeout=5.0,
        )
        actual = sig.get(
            use_monitor=False, timeout=5.0, connection_timeout=5.0,
        )
        if not math.isclose(actual, requested, rel_tol=0.0, abs_tol=1e-6):
            raise RuntimeError(
                f"{sig.pvname}: requested {requested!r}, "
                f"but fresh read returned {actual!r}"
            )
    except Exception:
        logger.exception(
            "%s: put/get fallback failed for %r", sig.pvname, requested,
        )
        raise
    logger.info(
        "%s: fallback verified %r; readback %r",
        sig.pvname, requested, actual,
    )
    status = StatusBase()
    status.set_finished()
    return status

def set_detz_in(gov_robot, distance):
    set_with_retry(gov_robot.dev.dz.target_In, distance)

def set_detz_out(gov_robot, distance):
    gov_robot.dev.dz.target_Out.set(distance)

def setGovRobot(gov_robot, state, wait=True):
  try:
    logger.info(f"setGovRobot{state}")
    if gov_robot.state.get() == state:
        logger.warning(f'governor already in state:  {state}')
    if gov_robot.state.get() == "M" and state != "SE":
        raise Exception(f'Governor can not transition from M to {state}')
    govStatus = gov_robot.set(state)
    # TODO ophyd object should check that the request is a valid state transition
    if wait:
      waitGov(govStatus)
    if wait and govStatus.success and gov_robot.state.get() != state:
      raise Exception(f'Did not reach expected state "{state}". actual state is "{gov_robot.state.get()}"')
    if ((wait and govStatus.success) or not wait) and state in ["SA", "DA", "DI", "SE"]:
      toggleLowMagCameraSettings(state)
    return govStatus
  except Exception as e:
    logger.error(f"Governor did not reach {state}: exception {e}")
    govStatus = StatusBase()
    govStatus.set_exception(e)
    return govStatus

def waitGov(status, timeout=GOVERNOR_TIMEOUT):
  try:
    # TODO add callback for periodic updates
    ophyd.status.wait(status, timeout)
  except (StatusTimeoutError, WaitTimeoutError) as e:
    message = 'Governor Timeout!'
    logger.error(message)
    #gui_message(message)

def waitGovNoSleep(timeout=GOVERNOR_TIMEOUT):
  pass

def toggleLowMagCameraSettings(stateCode):
  if (stateCode == "DA"):
    setPvDesc("lowMagGain", getBlConfig(LOW_MAG_GAIN_DA))
    setPvDesc("lowMagAcquireTime",getBlConfig(LOW_MAG_EXP_TIME_DA))
  else:
    setPvDesc("lowMagGain", getBlConfig(LOW_MAG_GAIN))
    setPvDesc("lowMagAcquireTime",getBlConfig(LOW_MAG_EXP_TIME))
