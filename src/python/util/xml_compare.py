# coding=utf-8
import doctest
from lxml import etree
import xml.etree.ElementTree as ET
import itertools

from lxml.builder import basestring

try:
    XMLParseError = ET.ParseError
except AttributeError:  # Python < 2.7
    from xml.parsers.expat import ExpatError as XMLParseError

RealOutputChecker = doctest.OutputChecker


def debug(*msg):
    import sys
    print >> sys.stderr, ' '.join(map(str, msg))


class HTMLOutputChecker(RealOutputChecker):

    def check_output(self, want, got, optionflags):
        normal = RealOutputChecker.check_output(self, want, got, optionflags)#先进行标准比较
        if normal or not got:
            return normal
        try:
            want_xml = make_xml(want)
        except XMLParseError:
            pass
        else:
            try:
                got_xml = make_xml(got)
            except XMLParseError:
                pass
            else:
                if xml_compare(want_xml, got_xml):#如果标准比较为false且都能转换为XML树则进行XML比较
                    return True
        return False

    def output_difference(self, example, got, optionflags):
        actual = RealOutputChecker.output_difference(
            self, example, got, optionflags)
        want_xml = got_xml = None
        try:
            want_xml = make_xml(example.want)
            want_norm = make_string(want_xml)
        except XMLParseError as e:
            if example.want.startswith('<'):
                want_norm = '(bad XML: %s)' % e
                #  '<xml>%s</xml>' % example.want
            else:
                return actual
        try:
            got_xml = make_xml(got)
            got_norm = make_string(got_xml)
        except XMLParseError as e:
            if example.want.startswith('<'):
                got_norm = '(bad XML: %s)' % e
            else:
                return actual
        s = '%s\nXML Wanted: %s\nXML Got   : %s\n' % (
            actual, want_norm, got_norm)
        if got_xml and want_xml:
            result = []
            xml_compare(want_xml, got_xml, result.append)
            s += 'Difference report:\n%s\n' % '\n'.join(result)
        return s


def xml_compare(old_xml, new_xml, path, reporter=None):
    """
    compare two xml trees, path saves the different nodes' path
    first parameter: oldXml, the parent commit tree node
    second parameter: new Xml, the current commit tree node
    path: recore the change path based on the tag
    reporter: callback function, to return the values
    """
    # get the element tag path in the current
    if old_xml is None and new_xml is None:
        return True
    if new_xml is None:
        if reporter:
            reporter(old_xml, new_xml, old_xml.tag, 'old', path)
        return False
    if old_xml is None:
        if reporter:
            reporter(old_xml, new_xml, new_xml.tag, 'new', path)
        return False
    path += (old_xml.tag[32:] + '/')
    # return condition
    if old_xml is None and new_xml is None:
        return True
    if old_xml is None:
        if reporter:
            reporter(old_xml, new_xml, new_xml.tag, 'new', path)
        return False
    if new_xml is None:
        if reporter:
            reporter(old_xml, new_xml, old_xml.tag, 'old', path)
        return False
    if old_xml.tag != new_xml.tag:  # tag is different
        if reporter:
            reporter(old_xml, new_xml, old_xml.tag, 'Tag', path)
        return False
    if not text_similar(old_xml.text, new_xml.text):
        if reporter:
            reporter(old_xml, new_xml, old_xml.tag, 'Test', path)
        return False
    if not text_compare(old_xml.tail, new_xml.tail):
        if reporter:
            reporter(old_xml, new_xml, old_xml.tag, 'Tail', path)
        return False
    old_xml_list = list(old_xml)
    new_xml_list = list(new_xml)
    old_compare_list = []
    new_compare_list = []
    # length is different, before return, need to find the different sub element
    # compare tostring of each node, and return the added node, and remove the node then continue to compare
    old_index = 0
    while old_index<len(old_xml_list):  # construct a pair
        new_index = 0
        while new_index < len(new_xml_list):
            if old_index >= len(old_xml_list):
                break
            # if the string of the node is exact the same, then remove the node.
            if etree.tostring(old_xml_list[old_index]) == etree.tostring(new_xml_list[new_index]):
                old_xml_list.remove(old_xml_list[old_index])
                new_xml_list.remove(new_xml_list[new_index])
            # if the tag and text of the node is exact the same, but the string is not the same, add this node to the comapre waiting list
            elif old_xml_list[old_index].tag == new_xml_list[new_index].tag and text_compare(old_xml_list[old_index].text, new_xml_list[new_index].text):  # and len(cl1[oldIndex])==len(cl2[newIndex])):
                old_compare_list.append(old_xml_list[old_index])
                new_compare_list.append(new_xml_list[new_index])
                old_xml_list.remove(old_xml_list[old_index])
                new_xml_list.remove(new_xml_list[new_index])
            elif old_xml_list[old_index].tag == new_xml_list[new_index].tag and text_similar(old_xml_list[old_index].text, new_xml_list[new_index].text):
                old_compare_list.append(old_xml_list[old_index])
                new_compare_list.append(new_xml_list[new_index])
                old_xml_list.remove(old_xml_list[old_index])
                new_xml_list.remove(new_xml_list[new_index])
            elif old_xml_list[old_index].tag == new_xml_list[new_index].tag:
                old_compare_list.append(old_xml_list[old_index])
                new_compare_list.append(new_xml_list[new_index])
                old_xml_list.remove(old_xml_list[old_index])
                new_xml_list.remove(new_xml_list[new_index])
            else:
                new_index += 1
        old_index += 1
    for old_xml in old_xml_list:
        reporter(old_xml, new_xml, old_xml.tag, 'old', path)
    for new_xml in new_xml_list:
        reporter(old_xml, new_xml, new_xml.tag, 'new', path)
    # itertools.izip_longest, if the length is different, fill None to the shorter list
    for old_xml, new_xml in zip(old_compare_list, new_compare_list):
        xml_compare(old_xml, new_xml, path, reporter=reporter)
    return True


def text_compare(t1, t2):
    if not t1 and not t2:
        return True
    if t1 == '*' or t2 == '*':
        return True
    return (t1 or '').strip() == (t2 or '').strip()#去除所有头尾空格再比较是否相等


def text_similar(t1,t2):
    if not t1 and not t2:
        return True
    if (t1 or '').strip()+(t2 or '').strip() == '{':  # some block doesn't contain {
        return True
    return (t1 or '').strip() == (t2 or '').strip()


def make_xml(s):
    return ET.XML('<xml>%s</xml>' % s)


def make_string(xml):
    if isinstance(xml, str):
        xml = make_xml(xml)
    s = ET.tostring(xml)
    if s == '<xml />':
        return ''
    assert s.startswith('<xml>') and s.endswith('</xml>'), repr(s)
    return s[5:-6].decode('utf-8')


def install():
    doctest.OutputChecker = HTMLOutputChecker
