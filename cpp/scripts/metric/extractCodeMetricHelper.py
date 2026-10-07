import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[3]))

from cpp.scripts.Constant import (
    srcml_ns, 
    basic_type, 
    info, warn, debug, error, trace
)


def perf_metric_extraction(diff_list, perf_metric_hash):
    """
    extract the code performance metrics
    input: xmlDiffList of the method level, each elememnt is a triple tuple
        triple[0]: current element in the etree
        triple[1]: parent  element in the etree
        triple[2]: tag of the current elememnt
    output:
        metrics dictionary: perf_metric_hash
    """
    # statementConut.clear() #clear statementConut data from last time
    diff_loop(diff_list, perf_metric_hash)
    diff_condition(diff_list, perf_metric_hash)#条件代码
    diff_control(diff_list, perf_metric_hash)#基础代码
    diff_exception(diff_list, perf_metric_hash)#基础代码
    diff_specifier(diff_list, perf_metric_hash)#基础代码
    diff_expensive_var(diff_list, perf_metric_hash)
    diff_expensive_parameter(diff_list, perf_metric_hash)
    diff_synchronization(diff_list, perf_metric_hash)
    diff_external_call(diff_list, perf_metric_hash)


def diff_loop(diff_list, perf_metric_hash):
    for diff in diff_list:
        diff_tag = diff[2][32:]  # the last one is diffTag, remove the ns {http://www.srcML.org/srcML/src}
        diff_info = diff[3]      # why the two xmls are different
        diff_path = diff[4]
        if diff_info == 'Test':  # sourse code change
            if '/for' in diff_path:
                perf_metric_hash['for_chg'] += 1
            elif'/while' in diff_path:
                perf_metric_hash['while_chg'] += 1
            elif '/do' in diff_path:
                perf_metric_hash['do_chg'] += 1
        elif diff_info == 'old':  # delete source code
            if diff_tag == 'for':
                perf_metric_hash['for_del'] += 1
            elif diff_tag == 'while':
                perf_metric_hash['while_del'] += 1
            elif diff_tag == 'do':
                perf_metric_hash['do_del'] += 1
        elif diff_info == 'new':  # add new source code
            if diff_tag == 'for':
                perf_metric_hash['for_add'] += 1
            elif diff_tag == 'while':
                perf_metric_hash['while_add'] += 1
            elif diff_tag == 'do':
                perf_metric_hash['do_add'] += 1
        else:
            pass


def diff_condition(diff_list, perf_metric_hash):
    for diff in diff_list:
        diff_tag = diff[2][32:]  # the last one is diffTag, remove the ns {http://www.srcML.org/srcML/src}
        diff_info = diff[3]      # why the two xmls are different
        diff_path = diff[4]
        if diff_info == 'Test':  # sourse code change
            if '/if' in diff_path:
                perf_metric_hash['if_chg'] += 1
            elif '/elseif' in diff_path:
                perf_metric_hash['elseif_chg'] += 1
            elif '/else' in diff_path:
                perf_metric_hash['else_chg'] += 1
        elif diff_info == 'old':  # delete source code
            if diff_tag == 'if':
                perf_metric_hash['if_del'] += 1
            elif diff_tag == 'elseif':
                perf_metric_hash['elseif_del'] += 1
            elif diff_tag == 'else':
                perf_metric_hash['else_del'] += 1
        elif diff_info == 'new':  # add new source code
            if diff_tag == 'if':
                perf_metric_hash['if_add'] += 1
            elif diff_tag == 'elseif':
                perf_metric_hash['elseif_add'] += 1
            elif diff_tag == 'else':
                perf_metric_hash['else_add'] += 1
        elif diff_info == 'Tail':
            if 'if' == diff_tag:
                perf_metric_hash['if_chg'] += 1
            elif 'elseif' == diff_tag:
                perf_metric_hash['elseif_chg']+=1
            elif 'else' == diff_tag:
                perf_metric_hash['else_chg'] += 1
        else:
            pass


def diff_control(diff_list, perf_metric_hash):
    for diff in diff_list:
        diff_info = diff[3]
        diff_tag = diff[2][32:]
        diff_path = diff[4]
        if diff_info == 'Test':
            if '/label' in diff_path:
                perf_metric_hash['label_chg'] += 1
            elif '/case' in diff_path:
                perf_metric_hash['case_chg'] += 1
            elif '/switch' in diff_path:
                perf_metric_hash['switch_chg'] += 1
            elif '/assert' in diff_path:
                perf_metric_hash['assert_chg'] += 1
            else:
                pass
        elif diff_info == 'old':
            if diff_tag == 'break':
                perf_metric_hash['break_del'] += 1
            elif diff_tag == 'continue':
                perf_metric_hash['continue_del'] += 1
            elif diff_tag == 'label':
                perf_metric_hash['label_del'] += 1
            elif diff_tag == 'return':
                perf_metric_hash['return_del'] += 1
            elif diff_tag == 'switch':
                perf_metric_hash['switch_del'] += 1
            elif diff_tag == 'case':
                perf_metric_hash['case_del'] += 1
            elif diff_tag == 'default':
                perf_metric_hash['default_del'] += 1
            elif diff_tag == 'assert':
                perf_metric_hash['assert_del'] += 1
            else:
                pass
        elif diff_info == 'new':
            if diff_tag == 'break':
                perf_metric_hash['break_add'] += 1
            elif diff_tag == 'continue':
                perf_metric_hash['continue_add'] += 1
            elif diff_tag == 'label':
                perf_metric_hash['label_add'] += 1
            elif diff_tag == 'return':
                perf_metric_hash['return_add'] += 1
            elif diff_tag == 'switch':
                perf_metric_hash['switch_add'] += 1
            elif diff_tag == 'case':
                perf_metric_hash['case_add'] += 1
            elif diff_tag == 'default':
                perf_metric_hash['default_add'] += 1
            elif diff_tag == 'assert':
                perf_metric_hash['assert_add'] += 1
            else:
                pass
        elif diff_info == 'Tail':
            if diff_tag == 'label':
                perf_metric_hash['label_chg'] += 1
            elif 'case'== diff_tag:
                perf_metric_hash['case_chg'] += 1
            elif 'switch' == diff_tag:
                perf_metric_hash['switch_chg'] += 1
            elif 'assert' == diff_tag:
                perf_metric_hash['assert_chg'] += 1
            else:
                pass
        else:
            pass


def diff_exception(diff_list, perf_metric_hash):
    for diff in diff_list:
        diff_info = diff[3]
        diff_path = diff[4]
        diff_tag = diff[2][32:]
        if diff_info == 'Test':
            if '/try' in diff_path:
                perf_metric_hash['try_chg'] += 1
            elif '/catch' in diff_path:
                perf_metric_hash['catch_chg'] += 1
            elif '/finally' in diff_path:
                perf_metric_hash['finally_chg'] += 1
            elif '/throw' in diff_path:
                perf_metric_hash['throw_chg'] += 1
            elif '/throws' in diff_path:
                perf_metric_hash['throws_chg'] += 1
            else:
                pass
        elif diff_info == 'old':
            if diff_tag == 'try':
                perf_metric_hash['try_del'] += 1
            elif diff_tag == 'catch':
                perf_metric_hash['catch_del'] += 1
            elif diff_tag == 'finally':
                perf_metric_hash['finally_del'] += 1
            elif diff_tag == 'throw':
                perf_metric_hash['throw_del'] += 1
            elif diff_tag == 'throws':
                perf_metric_hash['throws_del'] += 1
            else:
                pass
        elif diff_info == 'new':
            if diff_tag == 'try':
                perf_metric_hash['try_add'] += 1
            elif diff_tag == 'catch':
                perf_metric_hash['catch_add'] += 1
            elif diff_tag == 'finally':
                perf_metric_hash['finally_add'] += 1
            elif diff_tag == 'throw':
                perf_metric_hash['throw_add'] += 1
            elif diff_tag == 'throws':
                perf_metric_hash['throws_add'] += 1
            else:
                pass
        elif diff_info == 'Tail':
            if diff_tag == 'try':
                perf_metric_hash['try_chg'] += 1
            elif diff_tag == 'catch':
                perf_metric_hash['catch_chg'] += 1
            elif diff_tag == 'finally':
                perf_metric_hash['finally_chg'] += 1
            elif diff_tag == 'throw':
                perf_metric_hash['throw_chg'] += 1
            elif diff_tag == 'throws':
                perf_metric_hash['throws_chg'] += 1
            else:
                pass
        else:
            pass


def diff_specifier(diff_list, perf_metric_hash):
    for diff in diff_list:
        diff_info = diff[3]
        diff_tag = diff[2][32:]
        diff_path = diff[4]
        if diff_info == 'Test':
            pass
        elif diff_info == 'old':
            diff_test = diff[0].text
            if diff_tag == 'specifier' and diff_test == 'synchronized':
                perf_metric_hash['synchronized_del'] += 1
            elif diff_tag == 'specifier' and diff_test == 'final':
                perf_metric_hash['final_del'] += 1
            elif diff_tag == 'specifier' and diff_test == 'static':
                perf_metric_hash['static_del'] += 1
            else:
                pass
        elif diff_info == 'new':
            diff_test = diff[1].text
            if diff_tag == 'specifier' and diff_test == 'synchronized':
                perf_metric_hash['synchronized_add'] += 1
            elif diff_tag == 'specifier' and diff_test == 'final':
                perf_metric_hash['final_add'] += 1
            elif diff_tag == 'specifier' and diff_test == 'static':
                perf_metric_hash['static_add'] += 1
            else:
                pass
        elif diff_info == 'Tail':
            pass


def diff_synchronization(diff_list, perf_metric_hash):
    for diff in diff_list:
        diff_info = diff[3]
        diff_tag = diff[2][32:]
        diff_path = diff[4]
        if diff_info == 'Test':
            if '/synchronized' in diff_path:
                perf_metric_hash['synchronized_chg'] += 1
        elif diff_info == 'old':
            if 'synchronized' == diff_tag:
                perf_metric_hash['synchronized_del'] += 1
        elif diff_info == 'new':
            if 'synchronized' == diff_tag:
                perf_metric_hash['synchronized_add'] += 1
        elif diff_info == 'Tail':
            if 'syschronized' == diff_tag:
                perf_metric_hash['synchronized_chg'] += 1
        else:
            pass


def diff_expensive_var(diff_list, perf_metric_hash):
    """
    extract the expensive variable
    if the variable in parent commit is basic type, and the variable in current commit is not basic type, then it is the expensive variable.
    input: diffList
        oldxml tree :diffList[0]
        newxml tree :diffList[1]
    output:
        True: the variable is expensive
        False:the variable is not expensive
    """
    for diff in diff_list:
        diff_info = diff[3]      # why the two xmls are different
        if diff_info == 'Test':  # length is the same, but name(text is different)
            old_xml_node = diff[0]
            new_xml_node = diff[1]
            diff_path = diff[4]
            old_type = old_xml_node.text
            new_type = new_xml_node.text
            if (old_type in basic_type) and (new_type not in basic_type):
                if "decl/type/name" in diff_path:
                    perf_metric_hash['expVariable_add'] += 1
            if (old_type not in basic_type) and (new_type in basic_type):
                if "decl/type/name" in diff_path:
                    perf_metric_hash['expVariable_del'] += 1
        if diff_info == 'new':  # the node is in the new tree but not in the old tree
            new_xml_node = diff[1]
            xpath_exp_var_search=".//src:decl/src:type/src:name"
            new_var_types = new_xml_node.xpath(xpath_exp_var_search,namespaces=srcml_ns)
            for new_var_type in new_var_types:
                if new_var_type.text not in basic_type:
                    perf_metric_hash['expVariable_add'] += 1
        if diff_info == 'old':  # the node is in the old tree but not in the new tree
            old_xml_node = diff[0]
            xpath_exp_var_search=".//src:decl/src:type/src:name"
            old_var_types = old_xml_node.xpath(xpath_exp_var_search,namespaces=srcml_ns)
            for oldVarType in old_var_types:
                if oldVarType.text not in basic_type:
                    perf_metric_hash['expVariable_del'] += 1


def diff_expensive_parameter(diff_list, perf_metric_hash):
    """
    extract the expensive parameter
    if the parameter in parent commit is basic type, and the parameter in current commit is not basic type, then it is the expensive parameter.
    input: diffList
        oldxml tree :diffList[0]
        newxml tree :diffList[1]
    output:
        True: the parameter is expensive
        False:the parameter is not expensive
    """
    for diff in diff_list:
        diff_info = diff[3]      # why the two xmls are different
        if diff_info == 'Test':  # length is the same, but name(text is different)
            old_xml_node = diff[0]
            new_xml_node = diff[1]
            diff_path = diff[4]
            old_type = old_xml_node.text
            new_type = new_xml_node.text
            if (old_type in basic_type) and (new_type not in basic_type):
                if "parameter/decl/type/name" in diff_path:
                    perf_metric_hash['expParameter_add'] += 1
            if (old_type not in basic_type) and (new_type in basic_type):
                if "parameter/decl/type/name" in diff_path:
                    perf_metric_hash['expParameter_del'] += 1
        if diff_info == 'new':  # the node is in the new tree but not in the old tree
            new_xml_node = diff[1]
            xpath_exp_var_search = ".//src:parameter/src:decl/src:type/src:name"
            new_var_types = new_xml_node.xpath(xpath_exp_var_search, namespaces=srcml_ns)
            for new_var_type in new_var_types:
                if new_var_type.text not in basic_type:
                    perf_metric_hash['expParameter_add'] += 1
        if diff_info == 'old':  # the node is in the old tree but not in the new tree
            old_xml_node = diff[0]
            xpath_exp_var_search=".//src:parameter/src:decl/src:type/src:name"
            old_var_types = old_xml_node.xpath(xpath_exp_var_search, namespaces=srcml_ns)
            for old_var_type in old_var_types:
                if old_var_type.text not in basic_type:
                    perf_metric_hash['expParameter_del'] += 1


def diff_external_call(diff_list, perf_metric_hash):
    """
    extract external function call
    consider add node or delete node
    logger function call
    """
    for diff in diff_list:
        diff_info = diff[3]      # why the two xmls are different
        if diff_info == 'new':   # the node is in the new tree but not in the old tree
            new_xml_node = diff[1]
            # xpathParameter extract the external call from the call statement, remember adding the present dir .
            xpath_extern_call_search = ".//src:call[src:name='%s']" % info
            xpath_extern_call_search += "|.//src:call[src:name='%s']" % warn
            xpath_extern_call_search += "|.//src:call[src:name='%s']" % debug
            xpath_extern_call_search += "|.//src:call[src:name='%s']" % error
            xpath_extern_call_search += "|.//src:call[src:name='%s']" % trace
            new_ext_calls = new_xml_node.xpath(xpath_extern_call_search, namespaces=srcml_ns)
            for _ in new_ext_calls:
                perf_metric_hash['externalCall_add'] += 1
                # print etree.tostring(newExtCall)
        if diff_info == 'old':  # the node is in the old tree but not in the new tree
            old_xml_node = diff[0]
            # xpathParameter extract the external call from the call statement, remember adding the present dir .
            xpath_extern_call_search = ".//src:call[src:name='%s']" % info
            xpath_extern_call_search += "|.//src:call[src:name='%s']" % warn
            xpath_extern_call_search += "|.//src:call[src:name='%s']" % debug
            xpath_extern_call_search += "|.//src:call[src:name='%s']" % error
            xpath_extern_call_search += "|.//src:call[src:name='%s']"% trace
            old_ext_calls = old_xml_node.xpath(xpath_extern_call_search, namespaces=srcml_ns)
            for _ in old_ext_calls:
                perf_metric_hash['externalCall_del'] += 1
