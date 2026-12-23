"""No outbound network during tests."""
import sys,unittest
from validate_offline import deny_network

if __name__=='__main__':
    sys.addaudithook(deny_network)
    result=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.discover('.',pattern='test_*.py'))
    sys.exit(not result.wasSuccessful())
